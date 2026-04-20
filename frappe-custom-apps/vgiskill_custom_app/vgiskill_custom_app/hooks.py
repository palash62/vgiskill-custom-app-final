app_name = "vgiskill_custom_app"
app_title = "Vgiskill Custom App"
app_publisher = "Vgiskill"
app_description = "Custom extensions and APIs for Frappe LMS"
app_email = "admin@example.com"
app_license = "MIT"

override_whitelisted_methods = {
	"lms.lms.api.get_sidebar_settings": "vgiskill_custom_app.api.get_sidebar_settings",
	"lms.lms.api.enroll_in_course": "vgiskill_custom_app.api.enroll_in_course",
	"lms.lms.api.get_lms_settings": "vgiskill_custom_app.api.get_lms_settings",
	"lms.lms.api.get_job_details": "vgiskill_custom_app.api.get_job_details",
	"lms.lms.api.get_job_opportunities": "vgiskill_custom_app.api.get_job_opportunities",
	"lms.lms.api.get_user_info": "vgiskill_custom_app.api.get_user_info",
	"lms.lms.api.upsert_chapter": "vgiskill_custom_app.api.upsert_chapter",
	# LMS frontend uses this for Link dropdown filters; older/newer stacks may pass
	# slightly different args which can cause 500s. We keep behavior but make it tolerant.
	"frappe.desk.search.search_link": "vgiskill_custom_app.api.search_link_compat",
}

doc_events = {
	"LMS Course": {
		# Keep hook in module that always exists; avoids import errors when
		# `api/course.py` is not present in deployed image.
		"before_validate": "vgiskill_custom_app.api.normalize_lms_course_plaintext_fields",
	}
}

