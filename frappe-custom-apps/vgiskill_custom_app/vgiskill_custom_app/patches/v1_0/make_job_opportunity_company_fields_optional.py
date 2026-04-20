"""Make Company Email Address and Company Logo optional on Job Opportunity."""
import frappe


def execute():
	doctype = "Job Opportunity"
	# Try common field names (LMS may use company_email or company_email_address)
	optional_fields = ["company_email_address", "company_email", "company_logo"]

	if not frappe.db.table_exists(doctype):
		return

	meta = frappe.get_meta(doctype)
	existing_fieldnames = {f.fieldname for f in meta.fields}

	for fieldname in optional_fields:
		if fieldname not in existing_fieldnames:
			continue
		# Skip if Property Setter already exists
		if frappe.db.exists(
			"Property Setter",
			{"doc_type": doctype, "field_name": fieldname, "property": "reqd"},
		):
			continue
		frappe.get_doc(
			{
				"doctype": "Property Setter",
				"doc_type": doctype,
				"doctype_or_field": "DocField",
				"field_name": fieldname,
				"property": "reqd",
				"value": "0",
				"property_type": "Check",
			}
		).insert(ignore_permissions=True)

	frappe.db.commit()
