#!/usr/bin/env python3
import sys
sys.path.insert(0, '/home/frappe/frappe-bench/apps/vgiskill_custom_app')
import vgiskill_custom_app.api as m
print("Module file:", m.__file__)
print("Has get_sidebar_settings:", hasattr(m, 'get_sidebar_settings'))
if hasattr(m, 'get_sidebar_settings'):
    print("Result:", m.get_sidebar_settings())
