# Test Sidebar API Inside Pod

## 1. Copy files to pod

```powershell
cd C:\Users\Dell\Downloads\vgiskill\lab-final-vgiskill

$POD = (kubectl get pods -l app=vgiskill-frappe -o jsonpath='{.items[0].metadata.name}')

kubectl cp "frappe-custom-apps/vgiskill_custom_app/vgiskill_custom_app/api/__init__.py" "${POD}:/home/frappe/frappe-bench/apps/vgiskill_custom_app/vgiskill_custom_app/api/__init__.py"

kubectl cp "frappe-custom-apps/vgiskill_custom_app/vgiskill_custom_app/hooks.py" "${POD}:/home/frappe/frappe-bench/apps/vgiskill_custom_app/vgiskill_custom_app/hooks.py"
```

## 2. Clear cache

```powershell
kubectl exec $POD -- bash -c "cd /home/frappe/frappe-bench && bench --site lms.localhost clear-cache"
```

## 3. Test in bench console

```powershell
kubectl exec -it $POD -- bash -c "cd /home/frappe/frappe-bench && bench --site lms.localhost console"
```

In the console, run:

```python
# 1. Check LMS Settings values
s = frappe.get_single("LMS Settings")
print("LMS Settings sidebar toggles:")
for k in ["courses", "batches", "certifications", "jobs", "statistics", "notifications", "programming_exercises"]:
    print(f"  {k}: {s.get(k)}")

# 2. Call our override directly
from vgiskill_custom_app.api import get_sidebar_settings
result = get_sidebar_settings()
print("\nget_sidebar_settings() result:")
print(result)

# 3. Simulate logged-in learner (palash62)
frappe.set_user("ppalash62@gmail.com")
result2 = get_sidebar_settings()
print("\nAs learner:")
print(result2)

# 4. Simulate Guest
frappe.set_user("Guest")
result3 = get_sidebar_settings()
print("\nAs Guest (allow_guest_access=%s):" % s.get("allow_guest_access"))
print(result3)

exit()
```

## 4. Verify HTTP API

After restarting the pod (so gunicorn loads new code):

```powershell
kubectl rollout restart deployment vgiskill-frappe
```

Then in browser or curl (as logged-in learner), check:

```
https://lab.vgiskill.ai/api/method/lms.lms.api.get_sidebar_settings
```

Expected: `{"message": {"courses": 1, "batches": 1, ...}}` (not empty `[]`)

## 5. Expected output

- `get_sidebar_settings()` should return a dict with keys: courses, batches, certifications, jobs, statistics, notifications, programming_exercises (values 0 or 1).
- If admin enabled Courses, Batches, Jobs, etc. in LMS Settings → Sidebar, those keys should be 1.
- Learner sidebar should then show only the enabled items.
