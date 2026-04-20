#!/usr/bin/env python3
"""Test get_sidebar_settings in pod: bench --site SITE execute scripts.test_sidebar_pod.run"""
import frappe

def run():
    from vgiskill_custom_app.api import get_sidebar_settings

    # Test as learner (use a non-admin user; adjust if needed)
    test_user = "Administrator"
    for u in frappe.get_all("User", filters={"enabled": 1}, pluck="name", limit=5):
        if "Administrator" not in frappe.get_roles(u):
            test_user = u
            break

    print("=== As Administrator (should get original LMS, no labels) ===")
    frappe.set_user("Administrator")
    admin_result = get_sidebar_settings()
    print("labels" in (admin_result or {}) and "YES" or "NO (expected)")
    print()

    print("=== As learner:", test_user, "(should get our override with labels) ===")
    frappe.set_user(test_user)
    learner_result = get_sidebar_settings()
    print("Result:", learner_result)
    if isinstance(learner_result, dict):
        labels = learner_result.get("labels", {})
        print("labels.courses:", labels.get("courses", "(missing)"))
    print()
    print("OK - labels.courses should be 'Skill Accelerator' for learners")
