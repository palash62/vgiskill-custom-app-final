import hmac
import hashlib
import time
import urllib.parse
import inspect

import frappe
from frappe.utils import today
from frappe import _
from frappe.desk.search import search_link as _core_search_link
from frappe.integrations.frappe_providers.frappecloud_billing import current_site_info, is_fc_site
from lms.lms.api import get_lms_settings as _core_get_lms_settings


# -------------------------------------------------------------------------
# INTERNAL HELPERS FOR SSO
# -------------------------------------------------------------------------

def _get_sso_secret() -> str:
	"""Read shared SSO secret from site config (`vgiskill_sso_secret`)."""
	secret = getattr(frappe.local.conf, "vgiskill_sso_secret", None) or frappe.conf.get("vgiskill_sso_secret")
	if not secret:
		frappe.throw(
			_("SSO secret is not configured. Set 'vgiskill_sso_secret' in site_config.json."),
			title=_("SSO Not Configured"),
		)
	return secret


# -------------------------------------------------------------------------
# FRAPPE SEARCH LINK COMPAT (prevents filter dropdown 500s)
# -------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def search_link_compat(*args, **kwargs):
	"""
	Compatibility wrapper for `frappe.desk.search.search_link`.

	Some LMS/Frappe combinations send extra/renamed params to `search_link`, which
	can cause a server 500 and break pages like `/lms/job-openings` filters.

	This keeps the core behavior but filters kwargs to what the underlying
	`search_link` implementation actually accepts.
	"""
	# If frontend sends malformed payload (e.g. missing doctype), avoid 500s.
	if not kwargs.get("doctype"):
		return []

	try:
		sig = inspect.signature(_core_search_link)
		accepted = set(sig.parameters.keys())
		filtered_kwargs = {k: v for k, v in kwargs.items() if k in accepted}
		return _core_search_link(*args, **filtered_kwargs)
	except TypeError:
		# Fallback: core signatures can vary; try without kwargs.
		try:
			return _core_search_link(*args)
		except Exception:
			return []
	except Exception:
		# Never let search dropdown errors crash the Jobs page.
		return []


# -------------------------------------------------------------------------
# LMS USER INFO OVERRIDE (ensures strict booleans for UI)
# -------------------------------------------------------------------------

@frappe.whitelist()
def get_user_info():
	"""
	Override `lms.lms.api.get_user_info`.

	Reason: frontend UI checks `is_moderator === true` for things like "New Job".
	In some stacks / customizations, these flags can become non-boolean (0/1/None),
	which breaks strict checks and causes UI not to render controls.
	"""
	if frappe.session.user == "Guest":
		return None

	user = frappe.db.get_value(
		"User",
		frappe.session.user,
		["name", "email", "enabled", "user_image", "full_name", "user_type", "username"],
		as_dict=1,
	)
	user["roles"] = frappe.get_roles(user.name)

	roles = set(user["roles"] or [])
	user["is_instructor"] = bool("Course Creator" in roles)
	# LMS Jobs UI checks is_moderator for "New Job" visibility.
	# Treat admins as moderators for this permission gate.
	user["is_moderator"] = bool(
		"Moderator" in roles
		or "System Manager" in roles
		or user.get("name") == "Administrator"
	)
	user["is_evaluator"] = bool("Batch Evaluator" in roles)
	user["is_system_manager"] = bool("System Manager" in roles)

	user["is_student"] = bool(
		not user["is_instructor"] and not user["is_moderator"] and not user["is_evaluator"]
	)

	fc_site = bool(is_fc_site())
	user["is_fc_site"] = fc_site
	user["sitename"] = frappe.local.site
	user["developer_mode"] = bool(getattr(frappe.conf, "developer_mode", 0))

	if fc_site and user["is_system_manager"]:
		user["site_info"] = current_site_info()

	return user


@frappe.whitelist(allow_guest=True)
def get_lms_settings():
	"""
	Override LMS settings response for Jobs button visibility.
	Only admin/system-manager style users should see "New Job".
	"""
	settings = _core_get_lms_settings()
	if not settings:
		return settings

	user = frappe.session.user
	roles = set(frappe.get_roles(user)) if user and user != "Guest" else set()
	can_post_jobs = bool(
		user == "Administrator" or "System Manager" in roles or "Moderator" in roles
	)
	settings["allow_job_posting"] = can_post_jobs
	return settings


def _verify_sso_signature(user: str, course: str | None, ts: int, sig: str) -> None:
	"""Verify HMAC-SHA256 signature from vgiskill-be for SSO."""

	# basic freshness check (5 minutes)
	now = int(time.time())
	if abs(now - int(ts)) > 300:
		frappe.throw(_("SSO token expired. Please try again."), title=_("Invalid SSO Token"))

	secret = _get_sso_secret().encode("utf-8")
	message = f"{user}|{course or ''}|{ts}".encode("utf-8")
	expected = hmac.new(secret, message, hashlib.sha256).hexdigest()

	if not hmac.compare_digest(expected, sig or ""):
		frappe.throw(_("Invalid SSO signature."), title=_("Invalid SSO Token"))


# -------------------------------------------------------------------------
# OPTION A: LAB-SIDE SSO ENDPOINT
# -------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def sso_login(user: str, course: str | None = None, ts: int | None = None, sig: str | None = None):
	"""Single-sign-on entry point called from vgiskill-be.

	Query parameters:
	- user: email / user id to log in as (must exist as a User)
	- course: LMS Course docname to redirect to (optional)
	- ts: unix timestamp when token was generated
	- sig: hex HMAC-SHA256(user|course|ts, vgiskill_sso_secret)
	"""

	if not user or ts is None or not sig:
		frappe.throw(_("Missing SSO parameters."), title=_("Invalid SSO Token"))

	if not frappe.db.exists("User", user):
		frappe.throw(_("User does not exist: {0}").format(frappe.utils.escape_html(user)))

	_verify_sso_signature(user=user, course=course, ts=int(ts), sig=sig)

	frappe.local.login_manager.login_as(user)
	frappe.db.commit()

	if course:
		course_encoded = urllib.parse.quote(course, safe="")
		redirect_to = f"/lms/courses/{course_encoded}"
	else:
		redirect_to = "/lms"

	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = redirect_to

# -------------------------------------------------------------------------
# COUPON VALIDATION API
# -------------------------------------------------------------------------

@frappe.whitelist()
def validate_coupon(coupon_code, amount=None):
    """
    Validate LMS Coupon
    
    Args:
        coupon_code (str): Coupon code entered by user
        amount (float, optional): Cart amount
    
    Returns:
        dict: Coupon validation result
    """

    # ✅ सुरक्षा check
    if frappe.session.user == "Guest":
        frappe.throw(_("Please login to apply coupon."))

    # ✅ Fetch Coupon (Schema Correct)
    coupon = frappe.db.get_value(
        "LMS Coupon",
        {"code": coupon_code, "enabled": 1},
        [
            "name",
            "expires_on",
            "discount_type",
            "percentage_discount",
            "fixed_amount_discount",
            "usage_limit",
            "redemption_count"
        ],
        as_dict=True
    )

    if not coupon:
        return {
            "valid": False,
            "message": "Invalid Coupon"
        }

    # ✅ Expiry Check
    if coupon.expires_on and str(today()) > str(coupon.expires_on):
        return {
            "valid": False,
            "message": "Coupon Expired"
        }

    # ✅ Usage Limit Check
    if coupon.usage_limit and coupon.redemption_count >= coupon.usage_limit:
        return {
            "valid": False,
            "message": "Coupon Limit Reached"
        }

    # ✅ Discount Logic
    if coupon.discount_type == "Percentage":
        discount_value = coupon.percentage_discount
    else:
        discount_value = coupon.fixed_amount_discount

    return {
        "valid": True,
        "discount_type": coupon.discount_type,
        "discount_value": discount_value
    }
	
# -------------------------------------------------------------------------
# OPTIONAL: FINAL PRICE CALCULATION API ⭐⭐⭐
# -------------------------------------------------------------------------

@frappe.whitelist()
def calculate_discounted_price(amount, coupon_code=None):
    """
    Calculate final price after coupon
    
    Args:
        amount (float): Original amount
        coupon_code (str, optional): Coupon code
    
    Returns:
        dict: Pricing breakdown
    """

    if frappe.session.user == "Guest":
        frappe.throw(_("Login required."))

    original_amount = float(amount)
    discount_amount = 0

    if coupon_code:
        coupon_result = validate_coupon(coupon_code, original_amount)

        if not coupon_result.get("valid"):
            return coupon_result

        if coupon_result["discount_type"] == "Percentage":
            discount_amount = original_amount * coupon_result["discount_value"] / 100
        else:
            discount_amount = coupon_result["discount_value"]

    final_amount = max(original_amount - discount_amount, 0)

    return {
        "valid": True,
        "original_amount": original_amount,
        "discount_amount": discount_amount,
        "final_amount": final_amount
    }


# -------------------------------------------------------------------------
# OPTIONAL: COUPON USAGE UPDATE API ⭐⭐⭐
# (Call AFTER successful payment)
# -------------------------------------------------------------------------

@frappe.whitelist()
def mark_coupon_used(coupon_code):
    """
    Increment coupon redemption count
    
    Args:
        coupon_code (str): Coupon code
    """

    if frappe.session.user == "Guest":
        frappe.throw(_("Login required."))

    coupon_name = frappe.db.get_value(
        "LMS Coupon",
        {"code": coupon_code},
        "name"
    )

    if not coupon_name:
        frappe.throw(_("Invalid Coupon"))

    frappe.db.sql("""
        UPDATE `tabLMS Coupon`
        SET redemption_count = redemption_count + 1
        WHERE name = %s
    """, coupon_name)

    frappe.db.commit()

    return {
        "success": True,
        "message": "Coupon usage updated"
    }	

# @frappe.whitelist(allow_guest=True)
# def get_public_courses():
#     """Return a list of published LMS courses for guest/3rd‑party use."""
#     courses = frappe.get_all(
#         "LMS Course",
#         filters={"published": 1},
#         fields=[
#             "title",
#             "short_introduction",
#             "image",
#             "course_price",
#             "currency",
#             "paid_course",
#             "published_on",
#             "featured",
#         ],
#         order_by="published_on desc",
#     )
#     return {"courses": courses}


@frappe.whitelist()
def enroll_in_course(course, payment=None, amount=None):
	"""
	Enroll the current user in a course.
	
	Args:
		course: Course name (document name of LMS Course)
		payment: Optional payment name (LMS Payment document name) for paid courses
		amount: Optional final payable amount after discount/coupon
	
	Returns:
		Dictionary with enrollment details
	"""
	if frappe.session.user == "Guest":
		frappe.throw(_("Please login to enroll in the course."))
	
	# Check if course exists and is published
	if not frappe.db.exists("LMS Course", course):
		frappe.throw(_("Course not found: {0}").format(course))
	
	course_doc = frappe.get_doc("LMS Course", course)
	if not course_doc.published:
		frappe.throw(_("This course is not published yet."))

	def _safe_float(value):
		try:
			return float(value or 0)
		except (TypeError, ValueError):
			return 0.0

	# Base amount from course values; caller can pass final discounted payable amount.
	base_amount = max(
		_safe_float(course_doc.get("course_price")),
		_safe_float(course_doc.get("amount_usd")),
	)
	payable_amount = _safe_float(amount) if amount is not None else base_amount

	# For near-zero payable checkout, do not mutate course pricing flags here.
	# Changing LMS Course can hit lock timeouts under concurrent traffic.
	# We satisfy eligibility by linking a completed zero-value LMS Payment.
	
	# Check if already enrolled
	enrollment_filters = {"member": frappe.session.user, "course": course}
	if frappe.db.exists("LMS Enrollment", enrollment_filters):
		enrollment_name = frappe.db.get_value("LMS Enrollment", enrollment_filters, "name")
		return {
			"success": True,
			"message": "Already enrolled in this course",
			"enrollment": enrollment_name
		}
	
	# Create enrollment
	enrollment = frappe.new_doc("LMS Enrollment")
	enrollment_data = {
		"member": frappe.session.user,
		"course": course,
	}
	
	# Link payment if provided (for paid courses)
	if payment:
		# Verify payment exists and is valid
		if frappe.db.exists("LMS Payment", payment):
			enrollment_data["payment"] = payment
		else:
			frappe.throw(_("Payment record not found: {0}").format(payment))
	elif payable_amount < 1 and frappe.db.exists("DocType", "LMS Payment"):
		# For 100% discount / near-zero checkout, create an internal completed payment
		# so LMS enrollment eligibility validation succeeds without Razorpay.
		zero_payment = frappe.new_doc("LMS Payment")
		meta_fields = {d.fieldname for d in zero_payment.meta.fields}
		payment_data = {}
		if "member" in meta_fields:
			payment_data["member"] = frappe.session.user
		if "amount" in meta_fields:
			payment_data["amount"] = 0
		if "currency" in meta_fields:
			payment_data["currency"] = course_doc.get("currency") or "INR"
		if "status" in meta_fields:
			payment_data["status"] = "Completed"
		if "payment_received" in meta_fields:
			payment_data["payment_received"] = 1
		if "payment_method" in meta_fields:
			payment_data["payment_method"] = "Internal"
		if "payment_for_document_type" in meta_fields:
			payment_data["payment_for_document_type"] = "LMS Course"
		if "payment_for_document" in meta_fields:
			payment_data["payment_for_document"] = course
		if "reference_doctype" in meta_fields:
			payment_data["reference_doctype"] = "LMS Course"
		if "reference_docname" in meta_fields:
			payment_data["reference_docname"] = course
		if "payment_id" in meta_fields:
			payment_data["payment_id"] = f"FREE-{frappe.generate_hash(length=10)}"
		# Common mandatory billing fields in LMS Payment
		if "billing_name" in meta_fields:
			payment_data["billing_name"] = (
				frappe.db.get_value("User", frappe.session.user, "full_name")
				or frappe.session.user
			)
		if "address" in meta_fields:
			# `LMS Payment.address` is a Link field in this stack; it must reference
			# a valid Address docname (not free text).
			address_name = frappe.db.get_value(
				"Dynamic Link",
				{"link_doctype": "User", "link_name": frappe.session.user, "parenttype": "Address"},
				"parent",
			)
			if not address_name:
				address = frappe.new_doc("Address")
				address.update(
					{
						"address_title": frappe.db.get_value("User", frappe.session.user, "full_name")
						or frappe.session.user,
						"address_type": "Billing",
						"address_line1": "Auto-enroll free checkout",
						"city": "NA",
						"country": "India",
						"links": [{"link_doctype": "User", "link_name": frappe.session.user}],
					}
				)
				address.insert(ignore_permissions=True)
				address_name = address.name
			payment_data["address"] = address_name

		# Fill any still-mandatory empty Data/Text fields to avoid insert failure
		for df in zero_payment.meta.fields:
			if not getattr(df, "reqd", 0):
				continue
			if payment_data.get(df.fieldname):
				continue
			if df.fieldtype in ("Data", "Small Text", "Text", "Text Editor"):
				payment_data[df.fieldname] = "Auto-generated"
			elif df.fieldtype == "Int":
				payment_data[df.fieldname] = 0
			elif df.fieldtype in ("Float", "Currency"):
				payment_data[df.fieldname] = 0

		zero_payment.update(payment_data)
		zero_payment.insert(ignore_permissions=True)
		enrollment_data["payment"] = zero_payment.name
	
	enrollment.update(enrollment_data)
	enrollment.save(ignore_permissions=True)
	
	return {
		"success": True,
		"message": "Successfully enrolled in course",
		"enrollment": enrollment.name
	}


@frappe.whitelist(allow_guest=True)
def get_public_courses(filters=None, fields=None, limit_start=0, limit_page_length=20):
	"""
	Get list of published public courses.
	
	Args:
		filters: Dictionary of filters to apply (optional)
		fields: List of fields to return (optional)
		limit_start: Starting index for pagination (default: 0)
		limit_page_length: Number of records per page (default: 20)
	
	Returns:
		List of course dictionaries
	"""
	# Default filters - only published courses
	default_filters = {
		"published": 1,
		"upcoming": 0
	}
	
	# Merge with user-provided filters
	if filters:
		if isinstance(filters, str):
			import json
			filters = json.loads(filters)
		default_filters.update(filters)
	
	# Default fields to return
	default_fields = [
		"name",
		"title",
		"short_introduction",
		"description",
		"image",
		"video_link",
		"card_gradient",
		"category",
		"tags",
		"published_on",
		"featured",
		"course_price",
		"currency",
		"amount_usd",
		"paid_course",
		"enable_certification",
		"lessons",
		"enrollments",
		"rating"
	]
	
	# Use provided fields or defaults
	if fields:
		if isinstance(fields, str):
			import json
			fields = json.loads(fields)
		query_fields = fields
	else:
		query_fields = default_fields
	
	# Get courses
	courses = frappe.get_all(
		"LMS Course",
		filters=default_filters,
		fields=query_fields,
		order_by="published_on desc, creation desc",
		limit_start=limit_start,
		limit_page_length=limit_page_length
	)
	
	# Get total count for pagination
	total_count = frappe.db.count("LMS Course", filters=default_filters)
	
	# Format response
	response = {
		"courses": courses,
		"total_count": total_count,
		"limit_start": limit_start,
		"limit_page_length": limit_page_length
	}
	
	return response

@frappe.whitelist(allow_guest=True)
def get_upcoming_batches(limit=None):
	"""
	Get list of upcoming batches.
	
	Args:
		limit: Number of records to return (optional, defaults to all if not specified)
	
	Returns:
		Dictionary with list of batches
	"""
	from frappe.utils import today
	
	# Set default limit to a high number to get all batches, or use provided limit
	if limit is not None:
		try:
			limit = int(limit)
		except (ValueError, TypeError):
			limit = None
	
	# Build filters - only published batches with start_date >= today
	filters = [
		["start_date", ">=", today()],
		["published", "=", 1]
	]
		
	# Get batches with all relevant fields
	batches = frappe.get_all(
		"LMS Batch",
		filters=filters,
		fields=[
			"name", 
			"title",
			"description",
			"start_date", 
			"end_date", 
			"start_time", 
			"end_time",
			"timezone",
			"seat_count as seat_limit",
			"category",
			"medium",
			"paid_batch",
			"amount",
			"currency",
			"amount_usd"
		],
		order_by="start_date asc",
		limit_page_length=limit if limit else 0  # 0 means no limit
	)
	
	# Get instructor names for each batch
	for batch in batches:
		# Get Course Instructor records linked to this batch
		instructor_records = frappe.get_all(
			"Course Instructor",
			filters={"parent": batch.name, "parenttype": "LMS Batch"},
			fields=["instructor"],
			order_by="idx"
		)
		# Get instructor user names
		instructor_names = []
		for record in instructor_records:
			instructor_user = record.get("instructor")
			if instructor_user:
				# Get full name from User doctype
				full_name = frappe.db.get_value("User", instructor_user, "full_name")
				if full_name:
					instructor_names.append(full_name)
		batch["instructors"] = instructor_names
		batch["instructor"] = ", ".join(instructor_names) if instructor_names else None
	
	return {
		"data": batches,
		"count": len(batches),
		"success": True
	}


# -------------------------------------------------------------------------
# LMS JOB API (fix type annotations for Frappe type checking)
# -------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def get_job_details(job: str):
	"""Override lms.lms.api.get_job_details with proper type annotation."""
	return frappe.db.get_value(
		"Job Opportunity",
		job,
		[
			"job_title", "location", "country", "type", "work_mode",
			"company_name", "company_logo", "company_website", "name",
			"creation", "description", "owner",
		],
		as_dict=1,
	)


@frappe.whitelist(allow_guest=True)
def get_job_opportunities(filters: dict | None = None, orFilters: dict | None = None):
	"""
	Override lms.lms.api.get_job_opportunities with proper type annotations.
	Implements full logic to avoid LMS type-check issues.
	"""
	if not filters:
		filters = {}

	# Show all jobs regardless of UI "Open" filter.
	# The frontend currently always sends `status: "Open"` which hides jobs that
	# are not marked Open, even though they exist in API. For vgiskill we want
	# the public jobs page to show all.
	filters = dict(filters)
	filters.pop("status", None)

	jobs = frappe.get_all(
		"Job Opportunity",
		filters=filters,
		or_filters=orFilters or {},
		fields=[
			"job_title", "location", "country", "type", "work_mode",
			"company_name", "company_logo", "name", "creation", "description",
		],
		order_by="creation desc",
	)
	for job in jobs:
		job.description = frappe.utils.strip_html_tags(job.description or "")
		job.applicants = frappe.db.count("LMS Job Application", {"job": job.name})
	return jobs


# -------------------------------------------------------------------------
# LMS CHAPTER API (fix missing is_scorm_package when toggle is OFF)
# -------------------------------------------------------------------------

@frappe.whitelist()
def upsert_chapter(
	title: str,
	course: str,
	is_scorm_package: bool | None = False,
	scorm_package: dict | None = None,
	name: str | None = None,
):
	"""
	Override lms.lms.api.upsert_chapter. Makes is_scorm_package optional with default False.
	The LMS frontend omits this param when the SCORM toggle is OFF, causing a 500 error.
	"""
	from lms.lms import api as lms_api

	# Normalize: None, "", 0, "0" -> False; 1, "1", True -> True
	if is_scorm_package in (None, "", 0, "0", False):
		is_scorm_package = False
	else:
		is_scorm_package = bool(is_scorm_package)

	return lms_api.upsert_chapter(
		title=title,
		course=course,
		is_scorm_package=is_scorm_package,
		scorm_package=scorm_package,
		name=name,
	)


# -------------------------------------------------------------------------
# LMS SIDEBAR OVERRIDE (reads from LMS Settings)
# -------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def get_sidebar_settings():
	"""
	Override lms.lms.api.get_sidebar_settings. Reads from LMS Settings and returns
	the exact structure the frontend expects. Only applies to learners; admins get
	the original LMS sidebar (full access).
	"""
	# Administrators: use original LMS behavior (full sidebar)
	if frappe.session.user == "Administrator" or "Administrator" in frappe.get_roles():
		from lms.lms import api as lms_api
		return lms_api.get_sidebar_settings()

	try:
		lms_settings = frappe.get_single("LMS Settings")
		if frappe.session.user == "Guest" and not lms_settings.get("allow_guest_access"):
			return []

		sidebar_items = frappe._dict()
		items = [
			"courses",
			"batches",
			"certifications",
			"jobs",
			"statistics",
			"notifications",
			"programming_exercises",
		]
		for item in items:
			val = lms_settings.get(item)
			sidebar_items[item] = 1 if val else 0

		web_pages = frappe.get_all(
			"LMS Sidebar Item",
			{"parenttype": "LMS Settings", "parentfield": "sidebar_items"},
			["web_page", "route", "title as label", "icon", "name"],
		)
		if web_pages:
			for page in web_pages:
				page.to = page.route
			sidebar_items.web_pages = web_pages

		result = dict(sidebar_items)
		# Custom labels for learners: "Courses" -> "Skill Accelerator"
		result["labels"] = {"courses": "Skill Accelerator"}
		return result
	except Exception:
		# Fallback: return all enabled so frontend at least gets structure
		return {
			"courses": 1, "batches": 1, "certifications": 0, "jobs": 1,
			"statistics": 1, "notifications": 1, "programming_exercises": 1,
			"labels": {"courses": "Skill Accelerator"},
		}


# -------------------------------------------------------------------------
# COURSE CHAPTERS API
# -------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def get_course_chapters(course, include_lessons=True):
	"""
	Get chapters for a course. Supports:
	- Chapter Reference (child table on LMS Course)
	- Course Chapter (filtered by course field)
	- LMS Chapter (if used in your setup)

	Args:
		course: LMS Course document name
		include_lessons: If True, include lessons in each chapter (default True)

	Returns:
		List of chapter dicts with name, title, idx, and optionally lessons
	"""
	if not course or not frappe.db.exists("LMS Course", course):
		return []

	chapters = []

	# 1. Try Chapter Reference (child table on LMS Course) - standard LMS structure
	chapter_refs = frappe.get_all(
		"Chapter Reference",
		filters={"parent": course, "parenttype": "LMS Course"},
		fields=["chapter as name", "idx"],
		order_by="idx asc",
	)
	if chapter_refs:
		for ref in chapter_refs:
			ch = _get_chapter_detail(ref["name"], ref.get("idx", 0), include_lessons)
			if ch:
				chapters.append(ch)
		return chapters

	# 2. Try Course Chapter (filtered by course field)
	course_chapters = frappe.get_all(
		"Course Chapter",
		filters={"course": course},
		fields=["name", "title", "idx"],
		order_by="idx asc",
	)
	if course_chapters:
		for i, ch in enumerate(course_chapters):
			chapters.append(_get_chapter_detail(ch["name"], ch.get("idx", i + 1), include_lessons))
		return chapters

	# 3. Try LMS Chapter (if doctype exists)
	if frappe.db.table_exists("LMS Chapter"):
		lms_chapters = frappe.get_all(
			"LMS Chapter",
			filters={"course": course},
			fields=["name", "title", "idx"],
			order_by="idx asc",
		)
		for i, ch in enumerate(lms_chapters):
			chapters.append(_get_chapter_detail(ch["name"], ch.get("idx", i + 1), include_lessons))

	return chapters


def _get_chapter_detail(chapter_name, idx, include_lessons):
	"""Get chapter title and optional lessons."""
	if not chapter_name:
		return None

	# Resolve doctype: Course Chapter or LMS Chapter
	doctype = "Course Chapter" if frappe.db.exists("Course Chapter", chapter_name) else None
	if not doctype and frappe.db.table_exists("LMS Chapter"):
		doctype = "LMS Chapter" if frappe.db.exists("LMS Chapter", chapter_name) else None
	if not doctype:
		return {"name": chapter_name, "title": chapter_name, "idx": idx, "lessons": []}

	ch = frappe.db.get_value(doctype, chapter_name, ["title", "name"], as_dict=True) or {}
	title = ch.get("title") or ch.get("name") or chapter_name

	result = {"name": chapter_name, "title": title, "idx": idx}
	if not include_lessons:
		result["lessons"] = []
		return result

	# Get lessons: Lesson Reference (child of chapter) or Course Lesson (chapter field)
	lessons = []
	lesson_refs = frappe.get_all(
		"Lesson Reference",
		filters={"parent": chapter_name, "parenttype": doctype},
		fields=["lesson as name", "idx"],
		order_by="idx asc",
	)
	if lesson_refs:
		for ref in lesson_refs:
			lesson_title = frappe.db.get_value("Course Lesson", ref["name"], "title") or ref["name"]
			lessons.append({"name": ref["name"], "title": lesson_title, "idx": ref.get("idx", 0)})
	else:
		# Fallback: Course Lesson with chapter field
		course_lessons = frappe.get_all(
			"Course Lesson",
			filters={"chapter": chapter_name},
			fields=["name", "title", "idx"],
			order_by="idx asc",
		)
		for i, les in enumerate(course_lessons):
			lessons.append({"name": les["name"], "title": les.get("title", les["name"]), "idx": les.get("idx", i + 1)})

	result["lessons"] = lessons
	return result


def normalize_lms_course_plaintext_fields(doc, method=None):
	"""
	Safe `before_validate` hook for LMS Course.

	Normalizes selected text fields by stripping HTML tags so downstream UI/search
	uses plain text consistently. Designed to be resilient and never block save.
	"""
	try:
		import html

		plain_fields = [
			"title",
			"short_introduction",
			"description",
		]
		for fieldname in plain_fields:
			if hasattr(doc, fieldname):
				value = doc.get(fieldname)
				if isinstance(value, str) and value:
					# First decode any HTML entities (&amp;, &nbsp;, etc.) then strip tags.
					unescaped = html.unescape(value)
					normalized = frappe.utils.strip_html_tags(unescaped).strip()
					doc.set(fieldname, normalized)
	except Exception:
		# This hook must never block course create/update.
		pass

