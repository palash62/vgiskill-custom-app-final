"""Test get_course_chapters API - run in bench: bench execute scripts.test_chapters_api.run"""
import json
import frappe


def run():
    course = frappe.db.get_value("LMS Course", {"published": 1}, "name") or frappe.db.get_value(
        "LMS Course", None, "name"
    )
    if not course:
        return {"error": "No course found", "course": None}

    from vgiskill_custom_app.api import get_course_chapters

    result = get_course_chapters(course, include_lessons=True)
    return {"course": course, "chapters": result}
