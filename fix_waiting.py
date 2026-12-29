import re

code = open("main.py", encoding="utf-8").read()

block = '''    wait_min = int(payload.actual_waiting_minutes or ride.get("actual_waiting_minutes") or 0)
    wait_charge = float(payload.extra_waiting_charge or ride.get("extra_waiting_charge") or 0)

    if not ride.get("is_multi_day"):
        final_fare = round(float(ride.get("fare") or 0) + wait_charge, 2)
        billable_km = final_km
        update_data = {
            "status": "completed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "passenger_status": "dropped",
            "total_km_driven": final_km,
            "actual_distance": final_km,
            "actual_km": final_km,
            "billable_km": billable_km,
            "total_days": 1,
            "total_nights": 0,
            "actual_waiting_minutes": wait_min,
            "extra_waiting_charge": wait_charge,
            "fare": final_fare,
            "total_fare": final_fare,
            "complete_otp": None,
        }
    else:'''

# wait_min से लेकर else: तक का टूटा हुआ हिस्सा, दोनों जगह बदलो
pattern = re.compile(
    r'[ ]*wait_min = int\(payload\.actual_waiting_minutes.*?^[ ]*else:',
    re.S | re.M,
)

code, n = pattern.subn(block, code)
print("Fixed blocks:", n)

open("main.py", "w", encoding="utf-8").write(code)

