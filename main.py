import os, json, time, jwt, uuid, math, httpx, asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, HTTPException, BackgroundTasks, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from supabase import create_client, Client
from dotenv import load_dotenv
import firebase_admin
from firebase_admin import credentials, messaging
from deep_translator import MyMemoryTranslator
from fastapi import BackgroundTasks
import re


load_dotenv()

app = FastAPI(title="Rivo Taxi API - Final 23.0 Optimized (All Features Same)")

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["*"], allow_headers=["*"])

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or os.getenv("SUPABASE_SERVICE_KEY")

from supabase import create_client, Client
from supabase.lib.client_options import ClientOptions  # 🔥 यह इम्पोर्ट जरूरी है


# Supabase क्लाइंट को सही तरीके से बनाएं
supabase: Client = create_client(
    SUPABASE_URL, 
    SUPABASE_KEY,
    options=ClientOptions(  # 🔥 ClientOptions का इस्तेमाल करें
    postgrest_client_timeout=30,  # 10 सेकंड में टाइमआउट
    storage_client_timeout=30,
 )
)


STRINGEE_API_KEY_SID = os.getenv("STRINGEE_API_KEY_SID")
STRINGEE_API_KEY_SECRET = os.getenv("STRINGEE_API_KEY_SECRET")
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY")
ADMIN_SECRET_KEY = os.getenv("ADMIN_SECRET_KEY", "rivo_jaipur_2026_default")


try:
    fj = os.getenv("FIREBASE_CREDENTIALS_JSON")
    if fj and not firebase_admin._apps:
        cred = credentials.Certificate(json.loads(fj))
        firebase_admin.initialize_app(cred)
        print("Firebase OK")
except Exception as e:
    print(f"Firebase Error: {e}")

# --- HELPERS (Optimized but Same Feature) ---
# --- TRANSLATION HELPER (100% Free) ---
@app.api_route("/", methods=["GET", "HEAD"])
def root():
    return {"status":"Rivo API 23.0 Optimized OK", "ok": True}
@app.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    return {"status":"ok", "ok": True}
def to_hindi_free(text: str) -> str:
    if not text or not text.strip():
        return ""
    if re.search('[\u0900-\u097F]', text):
        return text
    try:
        result = MyMemoryTranslator(source='en-US', target='hi-IN').translate(text)
        if result and re.search('[\u0900-\u097F]', result):
            return result
    except Exception as e:
        print(f"Translate Error: {e}")
    return text

def haversine(lat1, lon1, lat2, lon2):
    try:
        R = 6371.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
        return R * c
    except:
        return 99999.0

_vehicle_range_cache = {}
_vehicle_cache_time = 0
def get_range_from_vehicle_table(vehicle_type: str):
    global _vehicle_range_cache, _vehicle_cache_time
    try:
        # 5 मिनट तक Cache रखो
        now = time.time()
        if now - _vehicle_cache_time > 300:
            _vehicle_range_cache = {}
            _vehicle_cache_time = now
        v_type = vehicle_type.lower().strip()
        if v_type in _vehicle_range_cache:
            return _vehicle_range_cache[v_type]
        # Vehicle Table से Range लो
        res = supabase.table("vehicles").select("range").ilike("name", v_type).limit(1).execute()
        if res.data and res.data[0].get("range"):
            r = float(res.data[0]["range"])
            _vehicle_range_cache[v_type] = r
            print(f"Vehicle {v_type} Range = {r} KM (from vehicles table)")
            return r
    except Exception as e:
        print(f"Vehicle range fetch error: {e}")
    # Default अगर Vehicle में Range नहीं लिखा
    return 5.0


def get_range_by_vehicle(vehicle_type: str, db_range=None):
    if db_range is not None:
        try:
            r = float(db_range)
            if r > 0:
                return r
        except:
            pass
    return get_range_from_vehicle_table(vehicle_type)

def is_within_range(driver_range, distance):
    if driver_range is None:
        return True
    try:
        return float(distance) <= float(driver_range)
    except:
        return True

def get_time_slot(scheduled_time_str=None):
    try:
        if scheduled_time_str:
            dt = datetime.fromisoformat(str(scheduled_time_str).replace('Z','+00:00'))
            hour = dt.hour if dt.tzinfo is None else dt.astimezone(timezone(timedelta(hours=5, minutes=30))).hour

        else:
            now_ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
            hour = now_ist.hour
        if hour >= 20 or hour < 6:
            return "night"
        return "day"
    except:
        return "day"

def calculate_fare_by_type(vehicle_row, distance_km, trip_type, scheduled_time_str=None):
    slot = get_time_slot(scheduled_time_str)
    distance_km = float(distance_km)
    if trip_type == "pool":
        rate = float(vehicle_row.get("pool_night_per_km") or vehicle_row.get("pool_per_km") or 8.0) if slot == "night" else float(vehicle_row.get("pool_per_km") or 6.0)
        min_fare = float(vehicle_row.get("pool_min_fare") or 30.0)
    elif trip_type == "parcel":
        rate = float(vehicle_row.get("parcel_night_per_km") or vehicle_row.get("parcel_per_km") or 10.0) if slot == "night" else float(vehicle_row.get("parcel_per_km") or 8.0)
        min_fare = float(vehicle_row.get("parcel_min_fare") or 50.0)
    else:
        rate = float(vehicle_row.get("night_fare_per_km") or vehicle_row.get("fare_per_km") or 12.0) if slot == "night" else float(vehicle_row.get("fare_per_km") or 10.0)
        min_fare = float(vehicle_row.get("min_fare") or 50.0)
    fare = rate * distance_km
    if fare < min_fare:
        fare = min_fare
    return round(fare, 2), slot, rate

def is_point_along_route(curr_lat, curr_lng, drop_lat, drop_lng, new_lat, new_lng, max_dist_km=3.0):
    try:
        total_dist = haversine(curr_lat, curr_lng, drop_lat, drop_lng)
        d1 = haversine(curr_lat, curr_lng, new_lat, new_lng)
        d2 = haversine(new_lat, new_lng, drop_lat, drop_lng)
        if abs((d1 + d2) - total_dist) <= max_dist_km and d1 < total_dist and d1 > 0.2:
            return True, d1
        return False, 999
    except:
        return False, 999

# OPTIMIZED: Single Query se driver data lana
def enrich_ride_with_driver(ride: dict):
    driver_id = ride.get("driver_id")
    if not driver_id:
        return ride
    try:
        d_res = supabase.table("drivers").select("name,phone,vehicle_number,vehicle_type,photo_url,current_latitude,current_longitude,stringee_user_id").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
        if d_res.data:
            d = d_res.data[0]
            ride["driver_name"] = d.get("name") or ride.get("driver_name")
            ride["driver_phone"] = d.get("phone") or ride.get("driver_phone")
            ride["vehicle_number"] = d.get("vehicle_number") or ride.get("vehicle_number")
            ride["vehicle_type"] = ride.get("vehicle_type") or d.get("vehicle_type")
            ride["driver_photo"] = d.get("photo_url")
            ride["photo_url"] = d.get("photo_url")
            ride["driver_photo_url"] = d.get("photo_url")
            ride["driver_stringee_user_id"] = d.get("stringee_user_id") or ride.get("driver_stringee_user_id")
            ride["driver_current_latitude"] = d.get("current_latitude")
            ride["driver_current_longitude"] = d.get("current_longitude")
            # ✅ NEW: drivers टेबल की लोकेशन से pickup तक की दूरी
            try:
                _km = haversine(
                    float(d.get("current_latitude")),
                    float(d.get("current_longitude")),
                    float(ride.get("pickup_lat")),
                    float(ride.get("pickup_lng")),
                )
                if _km > 9000:
                    raise ValueError("location missing")
                ride["driver_distance_km"] = round(_km, 1)
                ride["driver_time_min"] = max(1, math.ceil(_km / 25 * 60))
            except:
               ride["driver_distance_km"] = None
               ride["driver_time_min"] = None
    except Exception as e:
        print(f"enrich error {e}")
    return ride


# OPTIMIZED: Offers ke liye batch fetch
def enrich_offers_with_photos(offers: list):
    if not offers:
        return offers
    try:
        driver_ids = list(set([o.get("driver_id") for o in offers if o.get("driver_id")]))
        if not driver_ids:
            return offers
        d_res = supabase.table("drivers").select("id,driver_id,photo_url,vehicle_number,name").in_("id", driver_ids).execute()
        d_res2 = supabase.table("drivers").select("id,driver_id,photo_url,vehicle_number,name").in_("driver_id", driver_ids).execute()
        all_d = (d_res.data or []) + (d_res2.data or [])
        d_map = {}
        for d in all_d:
            d_map[d.get("id")] = d
            d_map[d.get("driver_id")] = d
        for offer in offers:
            d = d_map.get(offer.get("driver_id"))
            if d:
                offer["driver_photo"] = d.get("photo_url")
                offer["photo_url"] = d.get("photo_url")
                offer["vehicle_number"] = offer.get("vehicle_number") or d.get("vehicle_number")
                offer["driver_name"] = d.get("name") or offer.get("driver_name")
    except Exception as e:
        print(f"enrich offers error {e}")
    return offers

class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[int, list[WebSocket]] = {}
        self.driver_connections: list[dict] = []
    async def connect(self, ride_id: int, ws: WebSocket):
        await ws.accept()
        if ride_id not in self.active_connections:
            self.active_connections[ride_id] = []
        self.active_connections[ride_id].append(ws)
    def disconnect(self, ride_id: int, ws: WebSocket):
        if ride_id in self.active_connections and ws in self.active_connections[ride_id]:
            self.active_connections[ride_id].remove(ws)
    async def broadcast(self, ride_id: int, msg: dict):
        if ride_id in self.active_connections:
            for c in list(self.active_connections[ride_id]):
                try:
                    await c.send_text(json.dumps(msg, default=str))
                except:
                    pass
    async def broadcast_new_offer(self, ride_id: int, offers: list):
        if ride_id in self.active_connections:
            for c in list(self.active_connections[ride_id]):
                try:
                    await c.send_text(json.dumps({"type":"new_driver_offer","ride_id":ride_id,"offers":offers}, default=str))
                except:
                    pass
    async def connect_driver(self, ws: WebSocket, vehicle_type: str = "", lat: float = None, lng: float = None, driver_range: float = None, driver_id: str = ""):
        await ws.accept()
        self.driver_connections = [d for d in self.driver_connections if d["ws"] != ws]
        if driver_id:
            self.driver_connections = [d for d in self.driver_connections if d.get("driver_id") != driver_id]
        self.driver_connections.append({
            "ws": ws, 
            "vehicle_type": vehicle_type.lower().strip(), 
            "lat": lat, 
            "lng": lng, 
            "range": driver_range, 
            "driver_id": driver_id
        })
    def update_driver_location(self, driver_id: str, lat: float, lng: float):
        for d in self.driver_connections:
            if d.get("driver_id") == driver_id:
                d["lat"] = lat
                d["lng"] = lng
    def disconnect_driver(self, ws: WebSocket):
        self.driver_connections = [d for d in self.driver_connections if d["ws"] != ws]
    async def broadcast_new_ride(self, ride_data: dict):
        req_type = str(ride_data.get('vehicle_type','')).lower().strip()
        if not req_type:
            return
        p_lat = float(ride_data.get('pickup_lat', 0))
        p_lng = float(ride_data.get('pickup_lng', 0))
        if p_lat == 0 or p_lng == 0:
            return
        safe_ride = {k: v for k, v in ride_data.items() if k != 'otp'}
        dead = []
        for driver in list(self.driver_connections):
            ws = driver["ws"]
            driver_v = str(driver.get("vehicle_type","")).lower().strip()
            # VEHICLE CHECK - खाली हो तो भी skip, car को bike मत भेजो
            if not driver_v or driver_v != req_type:
               continue
            # 2. Status null या ok हो
            d_status = str(driver.get("status") or "").lower().strip()
            if d_status not in ["", "null", "none", "ok", "available", "free"]:
               continue
            # 3. is_online True हो (memory में)
            if driver.get("is_online") == False:
               continue
            # 4. is_active True हो
            if driver.get("is_active") == False:
                continue
            d_lat = driver.get("lat")
            d_lng = driver.get("lng")
            # LOCATION CHECK - location नहीं तो बिल्कुल मत भेजो
            if d_lat is None or d_lng is None:
                continue
            try:
                d_lat_f = float(d_lat)
                d_lng_f = float(d_lng)
                if d_lat_f == 0 or d_lng_f == 0:
                    continue
                drange = get_range_from_vehicle_table(driver_v)
                dist = haversine(d_lat_f, d_lng_f, p_lat, p_lng)
                # RANGE CHECK - range के बाहर हो तो skip
                if drange is not None and dist > float(drange):
                    continue
            except:
                continue
            try:
                await ws.send_text(json.dumps({"type":"new_ride_alert","ride":safe_ride}, default=str))
            except:
                dead.append(driver)
        for d in dead:
            try:
                self.driver_connections.remove(d)
            except:
                pass
    async def broadcast_ride_taken(self, ride_id: int):
        dead = []
        for driver in list(self.driver_connections):
            try:
                await driver["ws"].send_text(json.dumps({"type":"ride_taken","ride_id":ride_id}))
            except:
                dead.append(driver)
        for d in dead:
            try:
                self.driver_connections.remove(d)
            except:
                pass



manager = ConnectionManager()

def send_fcm_global(ride_data: dict, vehicle_type: str = ""):
    try:
        if not firebase_admin._apps:
            return
        v_type = vehicle_type.strip().lower()
        if not v_type:
            return
        all_drivers = supabase.table("drivers").select("fcm_token,vehicle_type,current_latitude,current_longitude,range,is_active,is_online").eq("is_online", True).neq("fcm_token", "").execute().data or []
        tokens = []
        p_lat = float(ride_data.get('pickup_lat', 0))
        p_lng = float(ride_data.get('pickup_lng', 0))
        for d in all_drivers:
            if d.get('is_active') == False:
                continue
            d_status = str(d.get("status") or "").lower().strip()
            if d_status not in ["", "null", "none", "ok", "available", "free"]:
                continue
            d_v = str(d.get('vehicle_type','')).lower().strip()
            if not d_v or d_v != v_type:
                continue
            d_lat = d.get('current_latitude')
            d_lng = d.get('current_longitude')
            if d_lat is None or d_lng is None:
                continue
            try:
                if float(d_lat) == 0 or float(d_lng) == 0:
                    continue
                drange = get_range_from_vehicle_table(d_v)
                dist = haversine(float(d_lat), float(d_lng), p_lat, p_lng)
                if drange is not None and dist > float(drange):
                    continue
            except:
                continue
            if d.get('fcm_token'):
                tokens.append(d['fcm_token'])
        tokens = list(set(tokens))
        if not tokens:
            print("No tokens - कोई driver range/location में नहीं")
            return

        trip = str(ride_data.get('trip_type','ride')).lower()
        seats_info = ""
        if "pool" in trip:
            seats_info = f" Seats:{ride_data.get('seats_booked',1)}/{ride_data.get('total_seats',3)}"
        if "parcel" in trip:
            title = f"PARCEL {vehicle_type}!"
        elif "pool" in trip:
            title = f"POOL {vehicle_type}!{seats_info}"
        else:
            title = f"RIDE {vehicle_type}!"
        cur = ride_data.get('currency') or ride_data.get('currency_symbol') or '₹'
        body = f"[{trip.upper()}{seats_info}] {ride_data.get('pickup_address','')[:40]} -> {ride_data.get('drop_address','')[:25]} | {cur}{ride_data.get('fare','')}"
        if ride_data.get('remark'):
            body = body + f" | Note: {str(ride_data.get('remark'))[:60]}"


        android_notif = messaging.AndroidNotification(
            channel_id='ride_channel_v6_final',
            priority='max',
            visibility='public',
        )
        android_config = messaging.AndroidConfig(priority='high', notification=android_notif)
        apns_config = messaging.APNSConfig(payload=messaging.APNSPayload(aps=messaging.Aps(sound='default', badge=1, content_available=True)))
        safe_ride = {k: v for k, v in ride_data.items() if k != 'otp'}

        # 🔥 एक ही कॉल में सभी ड्राइवर्स को मैसेज भेजें
        message = messaging.MulticastMessage(
            tokens=tokens,
            notification=messaging.Notification(title=title, body=body),
            data={
                'vehicle_type': v_type,
                'trip_type': trip,
                'ride_id': str(ride_data.get('id','')),
                'type': 'new_ride_alert',
                'fare': str(ride_data.get('fare','')),
                'click_action': 'FLUTTER_NOTIFICATION_CLICK',
                'ride_json': json.dumps(safe_ride, default=str)
            },
            android=android_config,
            apns=apns_config
        )
        response = messaging.send_each_for_multicast(message)
        print(f"✅ FCM Alert sent: {response.success_count} success, {response.failure_count} failed out of {len(tokens)} drivers")
    except Exception as e:
        print(f"❌ FCM Error {e}")




class RideCreateRequest(BaseModel):
    pickup_lat: float
    pickup_lng: float
    drop_lat: float
    drop_lng: float
    pickup_address: Optional[str]=None
    pickup_address_hi: Optional[str]=None
    drop_address: Optional[str]=None
    drop_address_hi: Optional[str]=None
    vehicle_type: str="Mini"
    distance: float
    fare: float
    scheduled_time: Optional[str]=None
    trip_type: str="ride"
    otp: str
    seats: int = 1
    fcm_token: Optional[str] = None           # <-- ADD
    rider_fcm_token: Optional[str] = None     # <-- ADD
    rider_name: Optional[str] = None
    rider_phone: Optional[str] = None
    rider_id: Optional[str] = None
    device_id: Optional[str] = None
    parcel_photo_url: Optional[str] = None
    parcel_photo: Optional[str] = None
    drop_phone: Optional[str] = None
    country: Optional[str] = None
    country_code: Optional[str] = None
    is_multi_day: Optional[bool] = False
    end_date: Optional[str] = None
    total_days: Optional[int] = 1
    total_nights: Optional[int] = 0
    per_km_used: Optional[float] = None
    min_km_used: Optional[float] = None
    night_charge_per_night: Optional[float] = None  
    remark: Optional[str] = None
    waiting_minutes: Optional[int] = 0
    waiting_charge_per_minute: Optional[float] = 2
class DriverLoginRequest(BaseModel):
    driver_id: Optional[str]=None
    phone: Optional[str]=None
    password: str
    fcm_token: Optional[str]=None
    mobile: Optional[str]=None
    username: Optional[str]=None

class OtpVerifyRequest(BaseModel):
    otp: str

class DriverLocationRequest(BaseModel):
    lat: Optional[float]=None
    lng: Optional[float]=None
    latitude: Optional[float]=None
    longitude: Optional[float]=None

class DriverOfferRequest(BaseModel):
    driver_id: str
    driver_name: Optional[str]=None
    offered_fare: float
    vehicle_type: Optional[str]=None

class AcceptOfferRequest(BaseModel):
    driver_id: str
    offered_fare: float

class PoolDropRequest(BaseModel):
    driver_id: str

def generate_stringee_token(user_id: str, ride_id: str=""):
    if not STRINGEE_API_KEY_SID or not STRINGEE_API_KEY_SECRET:
        return None, None
    raw = str(user_id).strip().replace(" ", "_").replace("+", "").replace("-", "_").lower()
    clean_id = "".join(c for c in raw if c.isalnum() or c == "_")
    if len(clean_id) < 3:
        clean_id = f"user_{clean_id}_{uuid.uuid4().hex[:4]}"
    now = int(time.time())
    jti = f"{STRINGEE_API_KEY_SID}-{now}-{clean_id}-{ride_id}-{uuid.uuid4().hex[:6]}"
    payload = {"jti": jti, "iss": STRINGEE_API_KEY_SID, "exp": now+86400*7, "userId": clean_id, "icd": True, "rest_api": True}
    token = jwt.encode(payload, STRINGEE_API_KEY_SECRET, algorithm="HS256", headers={"cty": "stringee-api;v=1"})
    return token, clean_id

def send_rider_call_fcm(rider_user_id: str, driver_name: str, driver_id: str, ride_id: int):
    try:
        if not firebase_admin._apps:
            print("Firebase not init")
            return False
        # Rider का FCM Token निकालो
        rider_token = None
        try:
            r_res = supabase.table("rides").select("fcm_token, rider_fcm_token, stringee_token").eq("user_id", rider_user_id).order("id", desc=True).limit(1).execute()
            if r_res.data:
                row = r_res.data[0]
                rider_token = row.get("fcm_token") or row.get("rider_fcm_token")
                print(f"Found token from rides table: {rider_token[:20] if rider_token else 'None'}...")
        except Exception as e:
            print(f"Rides table token fetch error (column may not exist): {e}")
        try:
            # users table से
            u_res = supabase.table("users").select("fcm_token").eq("device_id", rider_user_id).limit(1).execute()
            if u_res.data and u_res.data[0].get("fcm_token"):
                rider_token = u_res.data[0].get("fcm_token")
            else:
                u_res = supabase.table("users").select("fcm_token").eq("user_id", rider_user_id).limit(1).execute()
                if u_res.data:
                    rider_token = u_res.data[0].get("fcm_token")
        except Exception as e:
            print(f"Get rider token error {e}")
        if not rider_token:
            print(f"No FCM token for rider {rider_user_id}")
            return False
        # IMPORTANT: सिर्फ data भेजो, notification मत भेजो - नहीं तो Background Handler नहीं चलेगा
        message = messaging.Message(
            token=rider_token,
            data={
                "type": "incoming_call",
                "callerName": driver_name or "Driver",
                "callerId": str(driver_id),
                "driver_name": driver_name or "Driver",
                "driver_id": str(driver_id),
                "ride_id": str(ride_id),
                "is_call": "true"
            },
            android=messaging.AndroidConfig(
                priority="high"
            )
        )
        response = messaging.send(message)
        print(f"✅ Call FCM sent to rider {rider_user_id}: {response}")
        return True
    except Exception as e:
        print(f"❌ Call FCM Error: {e}")
        return False
def send_driver_call_fcm(driver_id: str, rider_name: str, rider_user_id: str, ride_id: int, driver_stringee_token: str):
    try:
        if not firebase_admin._apps:
            return False
        driver_token = None
        try:
            d_res = supabase.table("drivers").select("fcm_token").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
            if d_res.data and d_res.data[0].get("fcm_token"):
                driver_token = d_res.data[0].get("fcm_token")
        except Exception as e:
            print(f"Driver token fetch error {e}")
        if not driver_token:
            print(f"No FCM token for driver {driver_id}")
            return False
        if not driver_stringee_token:
            print(f"No Stringee token for driver {driver_id}")
            return False
        call_id = f"call_{ride_id}_{int(time.time())}"
        message = messaging.Message(
            token=driver_token,
            data={
                "type": "incoming_call",
                "call_id": call_id,
                "rider_name": rider_name or "Rider",
                "rider_id": str(rider_user_id),
                "caller_id": str(rider_user_id),
                "ride_id": str(ride_id),
                "stringee_token": driver_stringee_token,
            },
            android=messaging.AndroidConfig(
                priority="high",
                ttl=timedelta(seconds=0),
            ),
            apns=messaging.APNSConfig(
                headers={"apns-priority": "10"},
                payload=messaging.APNSPayload(
                    aps=messaging.Aps(content_available=True)
                ),
            ),
        )
        response = messaging.send(message)
        print(f"✅ Driver Call FCM sent to {driver_id}: {response}")
        return True
    except Exception as e:
        print(f"❌ Driver Call FCM Error: {e}")
        return False


# 🔥 NEW HELPER: Rider ko WS + FCM dono bhejo - WebSocket-only ka asli fix
async def notify_rider_ride_update(ride_id: int, ride_final: dict, ws_type: str = "ride_accepted"):
    # 1. WebSocket - Rider ki khuli hui screen ko turant update karo (1-2 sec)
    try:
        await manager.broadcast(ride_id, {
            "type": ws_type,
            "status": ride_final.get("status", "accepted"),
            "ride_id": ride_id,
            "ride": ride_final,
            "data": ride_final,
        })
        print(f"✅ WS {ws_type} sent to rider for ride {ride_id}")
    except Exception as e:
        print(f"WS rider notify error {ride_id}: {e}")
    # 2. FCM - Agar app background me hai ya WS tut gaya to bhi pata chale
    try:
        if not firebase_admin._apps:
            return
        rider_token = ride_final.get("fcm_token") or ride_final.get("rider_fcm_token")
        # Token ride me na ho to users table se lo
        if not rider_token and ride_final.get("user_id"):
            try:
                u_res = supabase.table("users").select("fcm_token").eq("device_id", str(ride_final.get("user_id"))).limit(1).execute()
                if u_res.data and u_res.data[0].get("fcm_token"):
                    rider_token = u_res.data[0].get("fcm_token")
            except:
                pass
        if not rider_token:
            print(f"No FCM token for rider ride {ride_id}")
            return
        # Data-only FCM - taaki Flutter ka onMessage isko pakad sake
        msg = messaging.Message(
            token=rider_token,
            data={
                "type": ws_type,
                "ride_id": str(ride_id),
                "status": str(ride_final.get("status", "accepted")),
                "driver_name": str(ride_final.get("driver_name") or ""),
                "driver_phone": str(ride_final.get("driver_phone") or ""),
                "vehicle_number": str(ride_final.get("vehicle_number") or ""),
                "fare": str(ride_final.get("fare") or ""),
                "otp": str(ride_final.get("otp") or ""),
                "bill_json": json.dumps(ride_final.get("bill") or {}, default=str),
                "ride_json": json.dumps(ride_final, default=str),
            },
            android=messaging.AndroidConfig(priority="high"),
        )
        messaging.send(msg)
        print(f"✅ FCM {ws_type} sent to rider ride {ride_id}")
    except Exception as e:
        print(f"FCM rider notify error {ride_id}: {e}")


def send_complete_otp_to_rider(ride: dict, otp: str):
    try:
        if not firebase_admin._apps:
            return False
        rider_token = ride.get("fcm_token") or ride.get("rider_fcm_token")
        if not rider_token and ride.get("user_id"):
            try:
                u_res = supabase.table("users").select("fcm_token").eq("device_id", str(ride.get("user_id"))).limit(1).execute()
                if u_res.data and u_res.data[0].get("fcm_token"):
                    rider_token = u_res.data[0].get("fcm_token")
            except:
                pass
        if not rider_token:
            print(f"No FCM token for complete OTP ride {ride.get('id')}")
            return False
        msg = messaging.Message(
            token=rider_token,
            notification=messaging.Notification(
                title="Complete OTP",
                body=f"Ride Complete karne ke liye OTP: {otp}"
            ),
            data={
                "type": "complete_otp",
                "ride_id": str(ride.get("id")),
                "otp": str(otp),
                "complete_otp": str(otp),
            },
            android=messaging.AndroidConfig(priority="high"),
        )
        messaging.send(msg)
        print(f"✅ Complete OTP sent ride {ride.get('id')}")
        return True
    except Exception as e:
        print(f"Complete OTP FCM error {e}")
        return False

def archive_and_delete_ride(ride_id: int):
    try:
        res = supabase.table("rides").select("*").eq("id", ride_id).execute()
        if not res.data:
            return
        ride_data = res.data[0]
        original_id = ride_data.get('id')
        ride_data.pop('id', None)
        ride_data['original_ride_id'] = original_id
        ride_data['archived_at'] = datetime.now(timezone.utc).isoformat()
        try:
            supabase.table("rides_archive").insert(ride_data).execute()
        except:
            try:
                minimal = {"original_ride_id": original_id, "user_id": ride_data.get('user_id'), "status": ride_data.get('status'), "fare": ride_data.get('fare'), "archived_at": datetime.now(timezone.utc).isoformat()}
                supabase.table("rides_archive").insert(minimal).execute()
            except:
                return
        try:
            supabase.table("rides").delete().eq("id", int(original_id)).execute()
        except:
            pass
        try:
            supabase.table("driver_offers").delete().eq("ride_id", int(original_id)).execute()
        except:
            pass
    except Exception as e:
        print(f"Archive Error {e}")
def make_bill(ride, final_fare, final_km, wait_min, agreed_wait, wait_rate, wait_charge):
    extra_min = max(0, wait_min - agreed_wait)
    base_fare = round(float(final_fare) - float(wait_charge), 2)
    return {
        "ride_id": ride.get("id"),
        "pickup_address": ride.get("pickup_address"),
        "drop_address": ride.get("drop_address"),
        "vehicle_type": ride.get("vehicle_type"),
        "vehicle_number": ride.get("vehicle_number"),
        "driver_name": ride.get("driver_name"),
        "distance_km": round(float(final_km or 0), 2),
        "base_fare": base_fare,
        "waiting_agreed_minutes": agreed_wait,
        "waiting_actual_minutes": wait_min,
        "waiting_extra_minutes": extra_min,
        "waiting_charge_per_minute": wait_rate,
        "waiting_charge": round(float(wait_charge), 2),
        "total_fare": round(float(final_fare), 2),
        "currency": ride.get("currency_symbol") or ride.get("currency") or "₹",
    }

TIMEOUT_MINUTES = 10
is_timeout_running = False

async def auto_timeout_checker():
    await asyncio.sleep(10)
    global is_timeout_running
    while True:
        if is_timeout_running:
            await asyncio.sleep(30)
            continue
        is_timeout_running = True
        try:
            now = datetime.now(timezone.utc)
            pending_res = await asyncio.to_thread(
                lambda: supabase.table("rides")
                .select("id,created_at,scheduled_time,status")
                .in_("status", ["pending", "searching"])
                .limit(20)
                .execute()
            )
            for r in pending_res.data or []:
                ride_id = r['id']
                created_at_str = r.get('created_at')
                scheduled_str = r.get('scheduled_time')
                should_timeout = False
                if not scheduled_str or str(scheduled_str).strip() in ["", "null", "None"]:
                    if created_at_str:
                        try:
                            created_dt = datetime.fromisoformat(str(created_at_str).replace('Z', '+00:00'))
                            if created_dt.tzinfo is None:
                                created_dt = created_dt.replace(tzinfo=timezone.utc)
                            if (now - created_dt).total_seconds() / 60 >= TIMEOUT_MINUTES:
                                should_timeout = True
                        except:
                            pass
                else:
                    try:
                        sched_dt = datetime.fromisoformat(str(scheduled_str).replace('Z', '+00:00'))
                        if sched_dt.tzinfo is None:
                            sched_dt = sched_dt.replace(tzinfo=timezone.utc)
                        if now >= sched_dt - timedelta(minutes=TIMEOUT_MINUTES):
                            should_timeout = True
                    except:
                        pass
                if should_timeout:
                    try:
                        await asyncio.to_thread(
                            lambda rid=ride_id: supabase.table("rides").update({"status": "timeout"}).eq("id", rid).execute()
                        )
                        await asyncio.to_thread(
                            lambda rid=ride_id: supabase.table("driver_offers").delete().eq("ride_id", rid).execute()
                        )
                        await manager.broadcast_ride_taken(ride_id)
                        print(f"Timeout Ride {ride_id}")
                        await asyncio.to_thread(archive_and_delete_ride, ride_id)
                    except Exception as e:
                        print(f"Timeout fail {ride_id}: {e}")
            try:
                rider_acc_res = await asyncio.to_thread(
                    lambda: supabase.table("rides").select("id,offer_expires_at,driver_id,vehicle_type").eq("status", "rider_accepted").limit(10).execute()
                )
                for r2 in rider_acc_res.data or []:
                    exp_str = r2.get("offer_expires_at")
                    if not exp_str:
                        continue
                    exp_dt = datetime.fromisoformat(str(exp_str).replace('Z', '+00:00'))
                    if exp_dt.tzinfo is None:
                        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                    if now >= exp_dt:
                        print(f"Offer Expired for ride {r2['id']}")
                        await asyncio.to_thread(
                            lambda rid=r2['id']: supabase.table("rides").update({
                                "status": "pending", "driver_id": None, "driver_name": None,
                                "driver_phone": None, "vehicle_number": None, "offer_expires_at": None
                            }).eq("id", rid).execute()
                        )
                        await asyncio.to_thread(
                            lambda rid=r2['id']: supabase.table("driver_offers").delete().eq("ride_id", rid).execute()
                        )
            except Exception as e:
                print(f"rider_accepted check error {e}")
        except Exception as e:
            print(f"auto_timeout outer error {e}")
        finally:
            is_timeout_running = False
        await asyncio.sleep(60)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(auto_timeout_checker())
 
    
    # 🔥 NAYA: स्टार्टअप पर Tunnel URL सिंक करने की कोशिश करें
  #asyncio.create_task(sync_tunnel_on_startup())
    
    print("Rivo API 23.0 + Mutual Ping OK")

async def sync_tunnel_on_startup():
    """
    स्टार्टअप पर cloudflared का इंतज़ार करें और URL सिंक करें
    """
    await asyncio.sleep(5)  # cloudflared को तैयार होने का समय दें
    max_retries = 5
    for attempt in range(max_retries):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get("http://127.0.0.1:20241/quicktunnel")
                if response.status_code == 200:
                    data = response.json()
                    hostname = data.get("hostname")
                    if hostname:
                        new_url = f"https://{hostname}"
                        supabase.table("app_config").update({"value": new_url}).eq("key", "api_base_url").execute()
                        print(f"✅ Auto-synced Tunnel URL to Supabase: {new_url}")
                        return
        except Exception as e:
            print(f"⚠️ Sync attempt {attempt + 1} failed: {e}")
            await asyncio.sleep(3)
    print("❌ Auto-sync failed after multiple attempts. You can manually call /admin/sync-tunnel-url")


@app.get("/admin/sync-tunnel-url")
async def sync_tunnel_url():
    """
    यह एंडपॉइंट लोकल cloudflared मेट्रिक्स सर्वर से Quick Tunnel URL पढ़ता है
    और उसे Supabase के app_config टेबल में अपडेट कर देता है।
    """
    try:
        # लोकल cloudflared मेट्रिक्स सर्वर से URL प्राप्त करें
        async with httpx.AsyncClient(timeout=10) as client:
            # ध्यान दें: पोर्ट 20241 आपके लॉग के अनुसार है, अगर बदले तो इसे अपडेट करें
            response = await client.get("http://127.0.0.1:20241/quicktunnel")
            
            if response.status_code != 200:
                raise HTTPException(500, "Tunnel URL not found. Is cloudflared running?")
            
            data = response.json()
            hostname = data.get("hostname")
            
            if not hostname:
                raise HTTPException(500, "No hostname found in tunnel response")

            new_url = f"https://{hostname}"
            print(f"🔄 Syncing Tunnel URL to Supabase: {new_url}")

            # Supabase में api_base_url अपडेट करें
            supabase.table("app_config").update({"value": new_url}).eq("key", "api_base_url").execute()
            
            return {"success": True, "url": new_url, "message": "Supabase updated!"}
            
    except Exception as e:
        print(f"❌ Tunnel Sync Error: {e}")
        raise HTTPException(500, str(e))

@app.get("/admin/check-timeout-now")
async def check_timeout_now():
    now = datetime.now(timezone.utc)
    pending = supabase.table("rides").select("id,created_at,scheduled_time,seats_booked,total_seats,pool_group_id,status").in_("status", ["pending","rider_accepted","searching"]).execute().data or []
    return {"now_utc": now.isoformat(), "pending_count": len(pending), "rides": pending}


@app.get("/rides/advance/{user_id}")
def get_advance_rides(user_id: str):
    try:
        res = supabase.table("rides").select("*").eq("user_id", user_id).not_.is_("scheduled_time", "null").order("scheduled_time", desc=False).execute()
        rides = res.data or []
        enriched = [enrich_ride_with_driver(r) for r in rides]
        return {"rides": enriched, "count": len(enriched)}
    except Exception as e:
        print(f"advance rides error {e}")
        return {"rides": [], "count": 0}
@app.put("/drivers/{driver_id}/offline")
async def set_driver_offline(driver_id: str):
    try:
        supabase.table("drivers").update({
            "is_online": False, 
            "last_seen": datetime.now(timezone.utc).isoformat()
        }).or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").execute()
        for d in list(manager.driver_connections):
            if d.get("driver_id") == driver_id:
                try:
                    await d["ws"].close()
                except:
                    pass
        manager.driver_connections = [d for d in manager.driver_connections if d.get("driver_id") != driver_id]
        return {"success": True}
    except Exception as e:
        print(f"offline error {e}")
        return {"success": False}




@app.put("/rides/{ride_id}/offer")
async def driver_make_offer(ride_id: int, payload: DriverOfferRequest):
    r_res = supabase.table("rides").select("id,status").eq("id", ride_id).execute()
    if not r_res.data:
        raise HTTPException(404, "Ride नहीं मिली")
    ride = r_res.data[0]
    if ride.get("status")!= "pending":
        raise HTTPException(400, "Direct Ride है - Offer नहीं, Direct Accept करो")
    busy = supabase.table("rides").select("id").eq("driver_id", payload.driver_id).in_("status", ["accepted","started","arrived","rider_accepted","complete_pending"]).limit(1).execute()
    if busy.data:
        same = supabase.table("rides").select("id").eq("id", ride_id).eq("driver_id", payload.driver_id).execute()
        if not same.data:
            raise HTTPException(409, "आप पहले से एक Ride पर हैं")
    offer_data = {
        "ride_id": ride_id,
        "driver_id": payload.driver_id,
        "driver_name": payload.driver_name or payload.driver_id,
        "vehicle_type": payload.vehicle_type or "Mini",
        "offered_fare": float(payload.offered_fare),
        "status": "pending"
    }
    supabase.table("driver_offers").upsert(offer_data, on_conflict="ride_id,driver_id").execute()
    offers_res = supabase.table("driver_offers").select("*").eq("ride_id", ride_id).eq("status","pending").order("offered_fare", desc=False).execute()
    offers = enrich_offers_with_photos(offers_res.data or [])
    await manager.broadcast_new_offer(ride_id, offers)
    await manager.broadcast(ride_id, {"type":"new_driver_offer","ride_id":ride_id,"offers":offers})
    return {"success": True, "offers": offers, "count": len(offers)}

@app.get("/rides/{ride_id}/offers")
def get_ride_offers(ride_id: int):
    res = supabase.table("driver_offers").select("*").eq("ride_id", ride_id).eq("status","pending").order("offered_fare", desc=False).limit(50).execute()
    offers = enrich_offers_with_photos(res.data or [])
    return {"ride_id": ride_id, "offers": offers, "count": len(offers)}
@app.get("/rides/{ride_id}")
def get_ride(ride_id: int):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if res.data:
        return enrich_ride_with_driver(res.data[0])
    # rides में नहीं मिली तो archive में original_ride_id से देखो
    res = supabase.table("rides_archive").select("*").eq("original_ride_id", ride_id).order("id", desc=True).limit(1).execute()
    if res.data:
        ride = dict(res.data[0])
        ride["id"] = ride_id
        ride["archived"] = True
        if not ride.get("status"):
            ride["status"] = "completed"
        return enrich_ride_with_driver(ride)
    raise HTTPException(404, "Ride not found")
@app.get("/rides/{ride_id}/bill")
def get_ride_bill(ride_id: int):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    ride = res.data[0] if res.data else None
    if not ride:
        res = supabase.table("rides_archive").select("*").eq("original_ride_id", ride_id).limit(1).execute()
        ride = res.data[0] if res.data else None
    if not ride:
        raise HTTPException(404, "Bill nahi mila")
    ride = enrich_ride_with_driver(ride)
    wait_min = int(ride.get("actual_waiting_minutes") or 0)
    agreed_wait = int(ride.get("waiting_minutes") or 0)
    wait_rate = float(ride.get("waiting_charge_per_minute") or 2)
    wait_charge = 0 if ride.get("is_multi_day") else float(ride.get("extra_waiting_charge") or 0)
    final_fare = float(ride.get("total_fare") or ride.get("fare") or 0)
    final_km = float(ride.get("actual_km") or ride.get("total_km_driven") or ride.get("distance") or 0)
    bill = make_bill(ride, final_fare, final_km, wait_min, agreed_wait, wait_rate, wait_charge)
    bill["ride_id"] = ride_id
    return {"success": True, "bill": bill}

SUPPORT_VOICE_PHONE = os.getenv("SUPPORT_VOICE_PHONE", "")  # वह तय नंबर, Render में डालना है
_voice_sent_cache = {}
_archive_words_cache = ()
_archive_words_time = 0

def send_voice_message(to_phone: str, text: str):
    """तय नंबर पर Voice Call करके संदेश सुनाओ"""
    if not to_phone:
        print("VOICE: SUPPORT_VOICE_PHONE set nahi hai")
        return False
    try:
        token, _ = generate_stringee_token("rivo_support", "voice_alert")
        r = httpx.post(
            "https://api.stringee.com/v1/call2/callout",
            headers={"X-STRINGEE-AUTH": token, "Content-Type": "application/json"},
            json={
                "from": {"type": "external", "number": os.getenv("STRINGEE_FROM_NUMBER", ""), "alias": "Rivo Taxi"},
                "to": [{"type": "external", "number": to_phone, "alias": "Support"}],
                "actions": [{"action": "talk", "text": text, "voice": "female", "language": "hi-in", "speed": 0}],
            },
            timeout=15,
        )
        print(f"VOICE to {to_phone}: {r.status_code} {r.text[:200]}")
        return r.status_code == 200
    except Exception as e:
        print(f"VOICE error {e}")
        return False

@app.get("/rides/{ride_id}/ai-ride-data")
def ai_ride_data(ride_id: int, user_id: str = Query(None),
                 rider_phone: str = Query(None), question: str = Query("")):
    ride, source = None, None

    # 1. पहले rides टेबल
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if res.data:
        ride, source = res.data[0], "rides"

    # 2. ride_id गलत/खाली हो तो rider_phone से ताज़ा राइड लो
    if not ride and rider_phone:
        res = (
            supabase.table("rides")
            .select("*")
            .eq("rider_phone", rider_phone)
            .order("id", desc=True)
            .limit(1)
            .execute()
        )
        if res.data:
            ride, source = res.data[0], "rides_by_phone"

    # 3. फिर भी न मिले तो user_id से ताज़ा राइड लो
    if not ride and user_id:
        res = (
            supabase.table("rides")
            .select("*")
            .eq("user_id", user_id)
            .order("id", desc=True)
            .limit(1)
            .execute()
        )
        if res.data:
            ride, source = res.data[0], "rides_by_user"

    # 4. archive में सिर्फ तभी जाओ जब सवाल search_archive=true वाले
    #    ai_questions के keyword से मिले, शब्द Supabase से आते हैं
    global _archive_words_cache, _archive_words_time
    _q = (question or "").lower()
    if time.time() - _archive_words_time > 300:
        try:
            _rows = supabase.table("ai_questions").select("keywords") \
                .eq("search_archive", True).eq("is_active", True).execute().data or []
            _words = []
            for _r in _rows:
                for _w in str(_r.get("keywords") or "").split(","):
                    _w = _w.strip().lower()
                    if _w:
                        _words.append(_w)
            _archive_words_cache = tuple(_words)
            _archive_words_time = time.time()
            print(f"AI archive words: {_archive_words_cache}")
        except Exception as e:
            print(f"archive words fetch error {e}")
    _allow_archive = any(w in _q for w in _archive_words_cache)
    print(f"AI allow_archive={_allow_archive} question={question}")

    if not ride and _allow_archive:
        res = supabase.table("rides_archive").select("*").eq("original_ride_id", ride_id).order("id", desc=True).limit(1).execute()

        if res.data:
            ride, source = res.data[0], "rides_archive"
    # 4b. archive में rider_phone से ताज़ा राइड
    if not ride and _allow_archive and rider_phone:
        res = supabase.table("rides_archive").select("*").eq("rider_phone", rider_phone).order("id", desc=True).limit(1).execute()
        if res.data:
            ride, source = res.data[0], "rides_archive"
    # 4c. archive में user_id से ताज़ा राइड
    if not ride and _allow_archive and user_id:
        res = supabase.table("rides_archive").select("*").eq("user_id", user_id).order("id", desc=True).limit(1).execute()
        if res.data:
            ride, source = res.data[0], "rides_archive"


    print(
        f"AI ride-data ride_id={ride_id} phone={rider_phone} "
        f"user_id={user_id} found={bool(ride)} source={source}"
    )

    # 5. वहाँ भी न मिले तो Voice Message, एक ही Ride पर 10 मिनट में दोबारा नहीं
    if not ride:
        now = time.time()
        voice_sent = False
        if now - _voice_sent_cache.get(ride_id, 0) > 600:
            _voice_sent_cache[ride_id] = now
            msg = (f"Rivo Taxi se suchna hai. Ride number {ride_id} ka record nahi mila. "
                   f"Rider ka number {rider_phone or user_id or 'nahi diya'} hai. "
                   f"Unhone poochha hai: {question}")
            voice_sent = send_voice_message(SUPPORT_VOICE_PHONE, msg)
            try:
                supabase.table("ai_voice_alerts").insert({
                    "ride_id": ride_id, "user_id": user_id,
                    "rider_phone": rider_phone, "question": question,
                    "sent_to": SUPPORT_VOICE_PHONE, "voice_sent": voice_sent,
                }).execute()
            except Exception as e:
                print(f"ai_voice_alerts insert error {e}")
        return {"found": False, "voice_sent": voice_sent,
                "driver_name": None, "driver_phone": None, "vehicle_number": None}

    ride = enrich_ride_with_driver(ride)
    if source == "rides_archive":
        ride["id"] = ride.get("original_ride_id") or ride_id
        ride["archived"] = True
    ride["found"] = True
    ride["waiting_free_minutes"] = 0
    ride["effective_free_waiting_minutes"] = int(ride.get("waiting_minutes") or 0)
    # ✅ NEW: vehicles से free waiting लाकर AI के लिए ride में जोड़ो
    # नाम के साथ country_code भी match करो, ताकि दूसरे देश की sedan न उठे
    try:
        _cc = str(ride.get("country_code") or "IN").strip()
        v_res = supabase.table("vehicles").select(
            "waiting_free_minutes,waiting_charge_per_minute"
        ).ilike("name", str(ride.get("vehicle_type") or "")) \
         .ilike("country_code", _cc).limit(1).execute()
        print(f"AI waiting vehicle={ride.get('vehicle_type')} country={_cc} found={bool(v_res.data)}")
        if v_res.data:
            _free = int(v_res.data[0].get("waiting_free_minutes") or 0)
            _selected = int(ride.get("waiting_minutes") or 0)
            ride["waiting_free_minutes"] = _free
            ride["effective_free_waiting_minutes"] = max(_free, _selected)
            if not ride.get("waiting_charge_per_minute"):
                ride["waiting_charge_per_minute"] = (
                    v_res.data[0].get("waiting_charge_per_minute") or 0)
    except Exception as e:
        print(f"AI waiting fetch error {e}")
    ride["source"] = source
    return ride
# ✅ NEW: keyword match na ho to Gemini, phir Groq se row id lo
AI_MATCH_PROMPT = """Rider ne taxi app me ye sawal bola hai: "{q}"
Neeche sawalo ki list hai, har line me id aur uske keyword hain:
{rows}
Rider ka sawal inme se jis se sabse zyada milta hai, sirf uska id number likho.
Kisi se na mile to sirf 0 likho. Aur kuch mat likho."""

async def _ai_id_gemini(prompt: str):
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        print("AI gemini: key nahi mili")
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
        )
    print("AI gemini", r.status_code, r.text[:200])
    if r.status_code != 200:
        return None
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]

async def _ai_id_groq(prompt: str):
    key = os.getenv("GROQ_API_KEY", "")
    if not key:
        print("AI groq: key nahi mili")
        return None
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            },
        )
    print("AI groq", r.status_code, r.text[:200])
    if r.status_code != 200:
        return None
    return r.json()["choices"][0]["message"]["content"]

@app.post("/ai/match")
async def ai_match(payload: dict):
    q = str(payload.get("question", "")).strip()
    rows = payload.get("rows", [])
    if not q or not rows:
        return {"id": 0}
    valid_ids = {int(r["id"]) for r in rows}
    lines = "\n".join(f"{r['id']}: {r['keywords']}" for r in rows)
    prompt = AI_MATCH_PROMPT.format(q=q, rows=lines)
    for fn in (_ai_id_gemini, _ai_id_groq):
        try:
            ans = await fn(prompt)
        except Exception as e:
            print("AI match error", e)
            ans = None
        if ans:
            m = re.search(r"\d+", ans)
            if m and int(m.group()) in valid_ids:
                print(f"AI match q={q} id={m.group()}")
                return {"id": int(m.group())}
    print(f"AI match q={q} id=0")
    return {"id": 0}
@app.put("/rides/{ride_id}/accept-offer")
async def rider_accept_offer(ride_id: int, payload: AcceptOfferRequest):
    d_res = supabase.table("drivers").select("id,name,phone,vehicle_number,vehicle_type,fcm_token,photo_url,stringee_user_id").or_(f"id.eq.{payload.driver_id},driver_id.eq.{payload.driver_id}").limit(1).execute()
    if not d_res.data:
        raise HTTPException(404, "Driver not found")
    driver = d_res.data[0]
    busy = supabase.table("rides").select("id").eq("driver_id", driver["id"]).in_("status", ["accepted","started","arrived","rider_accepted","complete_pending"]).limit(1).execute()
    if busy.data:
        raise HTTPException(409, "Driver दूसरी Ride पर है, दूसरा Offer चुनो")
    updated = supabase.table("rides").update({
        "driver_id": driver["id"],
        "driver_name": driver.get("name"),
        "driver_phone": driver.get("phone"),
        "vehicle_number": driver.get("vehicle_number"),
        "fare": float(payload.offered_fare),
        "status": "rider_accepted",
        "rider_accepted_at": datetime.now(timezone.utc).isoformat(),
        "offer_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat(),
    }).eq("id", ride_id).eq("status","pending").execute()
    if not updated.data:
        raise HTTPException(409, "Ride पहले ही ले ली गई")
    ride_data = updated.data[0]
    ride_data = enrich_ride_with_driver(ride_data)
    for d in list(manager.driver_connections):
        if d.get("driver_id") == driver["id"] or d.get("driver_id") == payload.driver_id:
            try:
                await d["ws"].send_text(json.dumps({
                    "type": "rider_accepted_your_offer",
                    "ride_id": ride_id,
                    "ride": ride_data,
                    "offered_fare": float(payload.offered_fare),
                    "expires_in": 120
                }, default=str))
            except:
                pass
    try:
        if driver.get("fcm_token"):
            msg = messaging.Message(
                notification=messaging.Notification(title="Offer Accepted! 🎉", body=f"Rider ने आपका ₹{payload.offered_fare} वाला Offer Accept किया, 2 मिनट में Confirm करो"),
                data={"type": "rider_accepted_your_offer", "ride_id": str(ride_id), "fare": str(payload.offered_fare)},
                token=driver.get("fcm_token")
            )
            messaging.send(msg)
    except Exception as e:
        print(f"FCM offer accept error {e}")
    await notify_rider_ride_update(ride_id, ride_data, ws_type="rider_accepted")
    await manager.broadcast_ride_taken(ride_id)
    return {"success": True, "ride": ride_data, "message": "Driver confirmation का इंतजार है (2 min)"}

@app.put("/rides/{ride_id}/driver-final-accept")
async def driver_final_accept(ride_id: int, driver_id: str = Query(...)):
    # 1. Ride चेक करो - rider_accepted status में होनी चाहिए और इसी driver की होनी चाहिए
    r_res = supabase.table("rides").select("*").eq("id", ride_id).eq("status", "rider_accepted").eq("driver_id", driver_id).execute()
    # Fallback: अगर driver_id से नहीं मिली तो id से भी ट्राई करो (car1 case)
    if not r_res.data:
        r_res = supabase.table("rides").select("*").eq("id", ride_id).eq("status", "rider_accepted").execute()
        # अगर दूसरे driver की है तो error
        if r_res.data and r_res.data[0].get("driver_id") != driver_id:
            # फिर भी check करो - कहीं id vs driver_id mismatch तो नहीं
            pass
    if not r_res.data:
        raise HTTPException(409, "Time Out! Ride वापस Pending में चली गई")
    ride = r_res.data[0]
    # 2. 2 मिनट का Expiry चेक
    try:
        exp_str = ride.get("offer_expires_at")
        if exp_str:
            exp_dt = datetime.fromisoformat(str(exp_str).replace('Z','+00:00'))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > exp_dt:
                print(f"Offer Expired for ride {ride_id}")
                supabase.table("rides").update({
                    "status": "pending", 
                    "driver_id": None, 
                    "driver_name": None, 
                    "driver_phone": None, 
                    "vehicle_number": None, 
                    "offer_expires_at": None,
                    "rider_accepted_at": None
                }).eq("id", ride_id).execute()
                supabase.table("driver_offers").delete().eq("ride_id", ride_id).execute()
                # Ride वापस सबको broadcast करो
                try:
                    new_data = supabase.table("rides").select("*").eq("id", ride_id).execute().data
                    if new_data:
                        await manager.broadcast_new_ride(new_data[0])
                        send_fcm_global(new_data[0], new_data[0].get('vehicle_type',''))
                except Exception as e:
                    print(f"broadcast error {e}")
                raise HTTPException(409, "2 मिनट खत्म, Ride Expire हो गई")
    except HTTPException:
        raise
    except Exception as e:
        print(f"final accept time check error {e}")
    # 3. Stringee Token Generate करो Calling के लिए
    driver_token, driver_clean_id = generate_stringee_token(driver_id, str(ride_id))
    # 4. Ride को Final Accepted करो
    updated = supabase.table("rides").update({
        "status": "accepted",
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "driver_stringee_token": driver_token,
        "driver_stringee_user_id": driver_clean_id,
        "offer_expires_at": None,
        "rider_accepted_at": None
    }).eq("id", ride_id).execute()
    if not updated.data:
        raise HTTPException(409, "Failed to accept - Try again")
    # 5. सारे Offers Delete करो
    try:
        supabase.table("driver_offers").delete().eq("ride_id", ride_id).execute()
    except Exception as e:
       print(f"delete offers error {e}")
    # 6. सब Drivers को बताओ Ride ले ली गई
    await manager.broadcast_ride_taken(ride_id)
    # 7. Final Ride Return करो - OTP Screen के लिए
    ride_final = enrich_ride_with_driver(updated.data[0])
    # 🔥 FIX: Rider ko WS + FCM bhejo - ab Rider ko "Driver mil gaya" dikhega
    await notify_rider_ride_update(ride_id, ride_final, ws_type="ride_accepted")
    print(f"✅ Driver {driver_id} Final Accepted Ride {ride_id} -> {ride_final.get('status')}")
    # Flutter App दोनों format समझ ले इसलिए 3 key में भेज रहा हूँ
    return {
       "success": True,
       "ride": ride_final,
       "data": ride_final,
       "status": "accepted",
       "message": "Ride Accepted - OTP Screen पर जाओ"
    }



@app.put("/rides/{ride_id}/driver-reject-offer")
async def driver_reject_offer(ride_id: int, driver_id: str = Query(...)):
    supabase.table("rides").update({
        "status":"pending",
        "driver_id": None,
        "driver_name": None,
        "driver_phone": None,
        "vehicle_number": None,
        "offer_expires_at": None,
        "rider_accepted_at": None
    }).eq("id", ride_id).eq("status","rider_accepted").eq("driver_id", driver_id).execute()
    supabase.table("driver_offers").delete().eq("ride_id", ride_id).eq("driver_id", driver_id).execute()
    remaining_res = supabase.table("driver_offers").select("*").eq("ride_id", ride_id).eq("status","pending").order("offered_fare", desc=False).execute()
    remaining_offers = enrich_offers_with_photos(remaining_res.data or [])
    await manager.broadcast(ride_id, {
        "type": "driver_rejected",
        "ride_id": ride_id,
        "rejected_driver_id": driver_id,
        "message": "Driver Busy है, दूसरा Offer चुनो",
        "offers": remaining_offers
    })
    try:
        new_data = supabase.table("rides").select("*").eq("id", ride_id).execute().data
        if new_data:
            await manager.broadcast_new_ride(new_data[0])
            send_fcm_global(new_data[0], new_data[0].get('vehicle_type',''))
    except Exception as e:
        print(f"broadcast new ride error {e}")
    return {"success": True, "message": "Rejected, Ride वापस Pending में", "offers": remaining_offers}

class CompleteRideRequest(BaseModel):
    total_km_driven: Optional[float] = 0
    actual_km: Optional[float] = 0
    actual_distance: Optional[float] = 0
    actual_waiting_minutes: Optional[int] = 0
    extra_waiting_charge: Optional[float] = 0
class VerifyCompleteOtpRequest(BaseModel):
    otp: str
    total_km_driven: Optional[float] = 0
    actual_km: Optional[float] = 0
    actual_distance: Optional[float] = 0
    actual_waiting_minutes: Optional[int] = 0
    extra_waiting_charge: Optional[float] = 0
# 1. Driver Complete dabayega — Ride COMPLETE NAHI hogi, sirf OTP jayega
@app.put("/rides/{ride_id}/update-km")
async def update_km_live(ride_id: int, data: dict):
    km = float(data.get("actual_km") or data.get("total_km_driven") or data.get("actual_distance") or 0)
    # ✅ Completed / Cancelled राइड पर KM मत बदलो
    r_res = supabase.table("rides").select("id,status").eq("id", ride_id).execute()
    if not r_res.data:
        raise HTTPException(404, "Ride nahi mili")
    if r_res.data[0].get("status") not in ["accepted", "started", "arrived", "complete_pending"]:
        return {"ok": False, "message": "Ride active nahi hai"}
    supabase.table("rides").update({
        "total_km_driven": km,
        "actual_distance": km,
        "actual_km": km,
    }).eq("id", ride_id).execute()
    # ✅ Rider को Live KM भेजो
    try:
        await manager.broadcast(ride_id, {"type": "km_updated", "ride_id": ride_id, "actual_km": km})
    except:
        pass
    return {"ok": True, "actual_km": km}

@app.put("/rides/{ride_id}/update-waiting")
async def update_waiting_live(ride_id: int, data: dict):
    r_res = supabase.table("rides").select("id,status").eq("id", ride_id).execute()
    if not r_res.data:
        raise HTTPException(404, "Ride nahi mili")
    if r_res.data[0].get("status") not in ["accepted", "started", "arrived", "complete_pending"]:
        return {"ok": False, "message": "Ride active nahi hai"}

    upd = {
        "actual_waiting_minutes": int(data.get("actual_waiting_minutes") or 0),
        "extra_waiting_charge": float(data.get("extra_waiting_charge") or 0),
    }
    # Driver App waiting_started_at bheje tabhi likho,
    # na bheje to purani value mat mitao
    if "waiting_started_at" in data:
        upd["waiting_started_at"] = data.get("waiting_started_at")

    supabase.table("rides").update(upd).eq("id", ride_id).execute()
    print(f"UPDATE-WAITING ride={ride_id} min={upd['actual_waiting_minutes']} charge={upd['extra_waiting_charge']}")

    # Rider ko live waiting batao
    try:
        await manager.broadcast(ride_id, {
            "type": "waiting_updated",
            "ride_id": ride_id,
            "actual_waiting_minutes": upd["actual_waiting_minutes"],
            "extra_waiting_charge": upd["extra_waiting_charge"],
        })
    except:
        pass
    return {"ok": True, **upd}




@app.put("/rides/{ride_id}/request-complete")
async def request_complete_ride(ride_id: int, payload: CompleteRideRequest):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if not res.data:
        raise HTTPException(404, "Ride nahi mili")
    ride = res.data[0]
    if ride.get("status") not in ["accepted", "started", "arrived", "complete_pending"]:
        raise HTTPException(400, "Ride complete karne layak nahi hai")
    if get_require_complete_otp(ride.get("vehicle_type") or "") == False:
         raise HTTPException(409, "DIRECT_COMPLETE_REQUIRED")
# ✅✅✅ यही मेन फिक्स है - टेबल वाला OTP ही रहेगा ✅✅✅
    # अगर राइड पहले से complete_pending है, तो टेबल में जो OTP है
    # वही वापस भेज दो, नया OTP मत बनाओ
    if ride.get("status") == "complete_pending" and ride.get("complete_otp"):
        print(f"TABLE WALA OTP HI BHEJA: {ride.get('complete_otp')}")
        supabase.table("rides").update({
           "actual_waiting_minutes": int(payload.actual_waiting_minutes or ride.get("actual_waiting_minutes") or 0),
           "extra_waiting_charge": float(payload.extra_waiting_charge or ride.get("extra_waiting_charge") or 0),
           }).eq("id", ride_id).execute()
        send_complete_otp_to_rider(ride, str(ride.get("complete_otp")))
        return {"success": True, "message": "OTP Rider ko bhej diya"}

    # इसके नीचे वाला पुराना OTP बनाने वाला कोड जैसा है वैसा ही रहने दो
    import random
    otp = f"{random.randint(100000, 999999)}"
    expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
    requested_at = datetime.now(timezone.utc).isoformat()

    _km = float(payload.total_km_driven or payload.actual_km or payload.actual_distance or ride.get("total_km_driven") or 0)
    supabase.table("rides").update({
      "status": "complete_pending",
      "complete_otp": otp,
      "complete_otp_expires": expires,
      "complete_requested_at": requested_at,
      "actual_waiting_minutes": int(payload.actual_waiting_minutes or ride.get("actual_waiting_minutes") or 0),
      "extra_waiting_charge": float(payload.extra_waiting_charge or ride.get("extra_waiting_charge") or 0),
      # Driver ne jo Km bheja usko save rakho, final bill verify par banega
      "total_km_driven": _km,
      "actual_distance": _km,
      "actual_km": _km,
    }).eq("id", ride_id).execute()
    send_complete_otp_to_rider(ride, otp)


    # Rider ki screen ko bhi batao — OTP aaya hai
    try:
        await manager.broadcast(ride_id, {"type": "complete_otp_sent", "ride_id": ride_id, "status": "complete_pending"})
    except:
        pass
    return {"success": True, "message": "OTP Rider ko bhej diya"}

# 2. Driver Rider wala OTP dalega — tabhi Final Complete + Final Bill
@app.put("/rides/{ride_id}/verify-complete-otp")
async def verify_complete_otp(ride_id: int, payload: VerifyCompleteOtpRequest, background_tasks: BackgroundTasks):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if not res.data:
        raise HTTPException(404, "Ride nahi mili")
    ride = res.data[0]

    # --- OTP CHECK - SIRF TABLE WALA OTP, NO EXPIRY ---
    db_otp = str(ride.get("complete_otp") or "").strip()
    user_otp = str(payload.otp or "").strip()
    print(f"CHECK Ride={ride_id} DB_COMPLETE_OTP={db_otp} USER_BHEJA_OTP={user_otp}")
    if db_otp == "" or user_otp != db_otp:
        raise HTTPException(400, "Galat OTP")

    # --- SAFE DATE PARSE HELPER - None ho to crash nahi hoga ---
    def safe_parse(v):
        if v is None or str(v) in ["", "None", "null"]:
            return None
        try:
            d = datetime.fromisoformat(str(v).replace('Z', '+00:00'))
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return d
        except Exception:
            return None

    start_dt = safe_parse(ride.get("scheduled_time") or ride.get("created_at")) or datetime.now(timezone.utc)
    complete_dt = safe_parse(ride.get("complete_requested_at")) or datetime.now(timezone.utc)

    s_date = start_dt.date()
    completed_date = complete_dt.date()

    # Planned End — multi-day me end_date, single-day me start hi
    planned_raw = ride.get("end_date") or ride.get("scheduled_time")
    planned_dt = safe_parse(planned_raw)
    planned_date = planned_dt.date() if planned_dt else s_date

    # Days = Max(End Date, Complete Date)
    billing_end_date = max(planned_date, completed_date)
    billing_days = (billing_end_date - s_date).days + 1
    if billing_days < 1:
        billing_days = 1

    # Nights = Start Date se Complete Button wali Date tak
    nights_stayed = (completed_date - s_date).days
    if nights_stayed < 0:
        nights_stayed = 0
    final_km = float(payload.total_km_driven or payload.actual_km or payload.actual_distance or ride.get("total_km_driven") or ride.get("distance") or 0)
    wait_min = int(payload.actual_waiting_minutes or ride.get("actual_waiting_minutes") or 0)
    agreed_wait = int(ride.get("waiting_minutes") or 0)
    wait_rate = float(ride.get("waiting_charge_per_minute") or 2)
    # Offer me bola gaya waiting se upar jitna gaya, sirf usi ka charge
    extra_wait_min = max(0, wait_min - agreed_wait)
    wait_charge = round(extra_wait_min * wait_rate, 2)
    # Single-day — purana fare + extra waiting charge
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
    else:
        # Multi-day — vehicles table wale rates se
        per_km = float(ride.get("per_km_used") or 20)
        min_km = float(ride.get("min_km_used") or 250)
        night_rate = float(ride.get("night_charge_per_night") or 500)
        billable_km = max(final_km, min_km * billing_days)
        final_fare = round(billable_km * per_km + nights_stayed * night_rate, 2)
        update_data = {
            "status": "completed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "passenger_status": "dropped",
            "total_km_driven": final_km,
            "actual_distance": final_km,
            "actual_km": final_km,
            "billable_km": billable_km,
            "total_days": billing_days,
            "total_nights": nights_stayed,
            "fare": final_fare,
            "total_fare": final_fare,
            "billing_end_date": billing_end_date.isoformat(),
            "actual_end_date": complete_dt.isoformat(),
            "complete_otp": None,
         }

    supabase.table("rides").update(update_data).eq("id", ride_id).execute()
    bill = make_bill(ride, final_fare, final_km, wait_min, agreed_wait, wait_rate, wait_charge if not ride.get("is_multi_day") else 0)
    print(f"BILL ride={ride_id} {bill}")
    try:
        ride_res = supabase.table("rides").select("*").eq("id", ride_id).execute()
        if ride_res.data:
            ride_final = enrich_ride_with_driver(ride_res.data[0])
            ride_final["bill"] = bill
            await notify_rider_ride_update(ride_id, ride_final, ws_type="completed")
    except Exception as e:
        print(f"verify-complete broadcast error {ride_id}: {e}")
    background_tasks.add_task(archive_and_delete_ride, ride_id)
    return {"success": True, "total_km_driven": final_km, "billable_km": billable_km, "total_days": billing_days if ride.get("is_multi_day") else 1, "total_nights": nights_stayed if ride.get("is_multi_day") else 0, "final_fare": final_fare, "actual_waiting_minutes": wait_min, "extra_waiting_charge": wait_charge, "bill": bill}


# ✅ NEW: Vehicle wise Complete OTP rule — Default TRUE (OTP माँगो)
_vehicle_otp_cache = {}
_vehicle_otp_cache_time = 0

def get_require_complete_otp(vehicle_type: str) -> bool:
    global _vehicle_otp_cache, _vehicle_otp_cache_time
    try:
        # 5 मिनट cache — हर ride पर DB मत मारो
        now = time.time()
        if now - _vehicle_otp_cache_time > 300:
            _vehicle_otp_cache = {}
            _vehicle_otp_cache_time = now

        v_type = (vehicle_type or "").lower().strip()
        if not v_type:
            return True
        if v_type in _vehicle_otp_cache:
            return _vehicle_otp_cache[v_type]

        res = supabase.table("vehicles").select("require_complete_otp").ilike("name", v_type).limit(1).execute()
        if res.data:
            val = res.data[0].get("require_complete_otp")
            # null / True = OTP चाहिए, सिर्फ False = Direct
            need_otp = True if val is None else bool(val)
        else:
            need_otp = True

        _vehicle_otp_cache[v_type] = need_otp
        return need_otp
    except Exception as e:
        print(f"require_complete_otp fetch error: {e}")
        return True

# ✅ NEW: Direct Complete — सिर्फ require_complete_otp = false वाली vehicle के लिए
@app.put("/rides/{ride_id}/complete-direct")
async def complete_direct_ride(ride_id: int, payload: CompleteRideRequest, background_tasks: BackgroundTasks):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if not res.data:
        raise HTTPException(404, "Ride nahi mili")
    ride = res.data[0]

    if ride.get("status") not in ["accepted", "started", "arrived", "complete_pending"]:
        raise HTTPException(400, "Ride complete karne layak nahi hai")

    # 🔒 SECURITY CHECK — Backend ही decide करेगा
    # Driver App से आई value पर भरोसा मत करो
    need_otp = get_require_complete_otp(ride.get("vehicle_type") or "")
    if need_otp:
        # OTP वाली ride गलती से भी Direct Complete नहीं होगी
        raise HTTPException(409, "OTP required")

    # --- नीचे का billing logic verify-complete-otp वाला ही है ---
    def safe_parse(v):
        if v is None or str(v) in ["", "None", "null"]:
            return None
        try:
            d = datetime.fromisoformat(str(v).replace('Z', '+00:00'))
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return d
        except Exception:
            return None

    start_dt = safe_parse(ride.get("scheduled_time") or ride.get("created_at")) or datetime.now(timezone.utc)
    complete_dt = safe_parse(ride.get("complete_requested_at")) or datetime.now(timezone.utc)

    s_date = start_dt.date()
    completed_date = complete_dt.date()

    planned_raw = ride.get("end_date") or ride.get("scheduled_time")
    planned_dt = safe_parse(planned_raw)
    planned_date = planned_dt.date() if planned_dt else s_date

    billing_end_date = max(planned_date, completed_date)
    billing_days = (billing_end_date - s_date).days + 1
    if billing_days < 1:
        billing_days = 1

    nights_stayed = (completed_date - s_date).days
    if nights_stayed < 0:
        nights_stayed = 0

    final_km = float(payload.total_km_driven or payload.actual_km or payload.actual_distance or ride.get("total_km_driven") or ride.get("distance") or 0)
    wait_min = int(payload.actual_waiting_minutes or ride.get("actual_waiting_minutes") or 0)
    agreed_wait = int(ride.get("waiting_minutes") or 0)
    wait_rate = float(ride.get("waiting_charge_per_minute") or 2)
    extra_wait_min = max(0, wait_min - agreed_wait)
    wait_charge = round(extra_wait_min * wait_rate, 2)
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
    else:
        per_km = float(ride.get("per_km_used") or 20)
        min_km = float(ride.get("min_km_used") or 250)
        night_rate = float(ride.get("night_charge_per_night") or 500)
        billable_km = max(final_km, min_km * billing_days)
        final_fare = round(billable_km * per_km + nights_stayed * night_rate, 2)
        update_data = {
            "status": "completed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "passenger_status": "dropped",
            "total_km_driven": final_km,
            "billable_km": billable_km,
            "actual_distance": final_km,
            "actual_km": final_km,
            "total_days": billing_days,
            "total_nights": nights_stayed,
            "fare": final_fare,
            "total_fare": final_fare,
            "billing_end_date": billing_end_date.isoformat(),
            "actual_end_date": complete_dt.isoformat(),
            "complete_otp": None,
        }

    supabase.table("rides").update(update_data).eq("id", ride_id).execute()
    bill = make_bill(ride, final_fare, final_km, wait_min, agreed_wait, wait_rate, wait_charge if not ride.get("is_multi_day") else 0)
    print(f"BILL ride={ride_id} {bill}")
    try:
        ride_res = supabase.table("rides").select("*").eq("id", ride_id).execute()
        if ride_res.data:
            ride_final = enrich_ride_with_driver(ride_res.data[0])
            ride_final["bill"] = bill
            await notify_rider_ride_update(ride_id, ride_final, ws_type="completed")
    except Exception as e:
        print(f"complete-direct broadcast error {ride_id}: {e}")

    background_tasks.add_task(archive_and_delete_ride, ride_id)
    return {"success": True, "total_km_driven": final_km, "billable_km": billable_km, "total_days": billing_days if ride.get("is_multi_day") else 1, "total_nights": nights_stayed if ride.get("is_multi_day") else 0, "final_fare": final_fare, "actual_waiting_minutes": wait_min, "extra_waiting_charge": wait_charge, "bill": bill}


# ✅ Purana /complete — Driver app purana ho to bhi na toote, isko request-complete par redirect karo
@app.put("/rides/{ride_id}/complete")
async def complete_ride_old(ride_id: int, payload: CompleteRideRequest):
    return await request_complete_ride(ride_id, payload)


    

@app.put("/rides/{ride_id}/drop-complete")
async def drop_single_pool_ride(ride_id: int, group_id: str = Query(None), driver_id: str = Query(None), background_tasks: BackgroundTasks = None):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if not res.data:
        raise HTTPException(404, "Ride नहीं मिली")
    ride = res.data[0]
    gid = group_id or ride.get("pool_group_id")
    # 🔥 FIX: Update se PEHLE ride ka data save kar lo, taaki broadcast me kaam aaye
    ride_before = enrich_ride_with_driver(dict(ride))
    supabase.table("rides").update({"status": "completed","passenger_status": "dropped","completed_at": datetime.now(timezone.utc).isoformat(),}).eq("id", ride_id).execute()
    # 🔥 FIX: Isi passenger ko batao - Tum drop ho gaye, Ride khatam
    try:
        ride_before["status"] = "completed"
        ride_before["passenger_status"] = "dropped"
        await notify_rider_ride_update(ride_id, ride_before, ws_type="completed")
        # Extra: Flutter ko saaf-saaf samajh aaye isliye drop wala type bhi bhejo
        await manager.broadcast(ride_id, {"type": "passenger_dropped", "status": "completed", "ride_id": ride_id, "ride": ride_before})
    except Exception as e:
        print(f"drop-complete broadcast error {ride_id}: {e}")
    if background_tasks is not None:
        background_tasks.add_task(archive_and_delete_ride, ride_id)
    else:
        try:
            archive_and_delete_ride(ride_id)
        except Exception:
            pass
    booked = 0
    total = 4
    if gid:
        remaining_res = supabase.table("rides").select("seats_booked,total_seats,max_pool_seats").eq("pool_group_id", gid).in_("status", ["accepted", "started"]).execute()
        remaining_data = remaining_res.data or []
        booked = sum([int(r.get("seats_booked") or 1) for r in remaining_data])
        if remaining_data:
            total = int(remaining_data[0].get("total_seats") or remaining_data[0].get("max_pool_seats") or 4)
    # 🔥 FIX: Baaki bache hue pool passengers ko bhi batao - 1 seat khali hui
    if gid:
        try:
            remaining_rides = supabase.table("rides").select("id").eq("pool_group_id", gid).in_("status", ["accepted", "started"]).execute().data or []
            for rr in remaining_rides:
                await manager.broadcast(int(rr["id"]), {
                    "type": "pool_seat_freed",
                    "ride_id": int(rr["id"]),
                    "booked_seats": booked,
                    "total_seats": total,
                    "left_seats": total - booked,
                    "dropped_ride_id": ride_id
                })
        except Exception as e:
            print(f"pool seat freed broadcast error: {e}")
    return {"success": True,"ride_id": ride_id,"status": "completed","booked_seats": booked,"total_seats": total,"left_seats": total - booked}



@app.get("/rides/pool/group/{group_id}/driver/{driver_id}")
def get_my_pooled_rides(group_id: str, driver_id: str):
    res = supabase.table("rides").select("*").eq("pool_group_id", group_id).eq("driver_id", driver_id).in_("status", ["accepted","started","arrived","pending","rider_accepted","searching"]).order("id", desc=False).execute()
    rides = res.data or []
    active = rides
    booked = sum([int(r.get("seats_booked") or 1) for r in active])
    total = 4
    if active:
        total = int(active[0].get("total_seats") or active[0].get("max_pool_seats") or 4)
    farthest = None
    max_dist = 0
    if active:
        first_pickup_lat = float(active[0].get("pickup_lat",0))
        first_pickup_lng = float(active[0].get("pickup_lng",0))
        for r in active:
            try:
                d_lat = float(r.get("drop_lat",0))
                d_lng = float(r.get("drop_lng",0))
                dist = haversine(first_pickup_lat, first_pickup_lng, d_lat, d_lng)
                if dist > max_dist:
                    max_dist = dist
                    farthest = {"lat": d_lat, "lng": d_lng, "ride_id": r["id"]}
            except:
                pass
    return {"rides": active,"booked_seats": booked,"total_seats": total,"left_seats": total - booked,"farthest_drop": farthest,"active_count": len(active),"total_count": len(active)}


class FeedbackRequest(BaseModel):
    driver_rating: Optional[int] = None
    driver_remark: Optional[str] = None
    app_rating: Optional[int] = None
    app_remark: Optional[str] = None

@app.put("/rides/{ride_id}/feedback")
def save_feedback(ride_id: int, payload: FeedbackRequest):
    data = {
        "driver_rating": payload.driver_rating,
        "driver_remark": payload.driver_remark,
        "app_rating": payload.app_rating,
        "app_remark": payload.app_remark,
    }
    try:
        res = supabase.table("rides").update(data).eq("id", ride_id).execute()
        if res.data:
            return {"success": True, "saved_in": "rides"}
        res2 = supabase.table("rides_archive").update(data).eq("original_ride_id", ride_id).execute()
        if res2.data:
            return {"success": True, "saved_in": "rides_archive"}
        return {"success": False, "message": "Ride nahi mili"}
    except Exception as e:
        print(f"feedback save error {ride_id}: {e}")
        raise HTTPException(500, str(e))

@app.put("/rides/{ride_id}/cancel")
async def cancel_ride(ride_id: int, background_tasks: BackgroundTasks, user_id: str = Query(None)):
    # 🔥 Cancel se PEHLE ride ka data le lo, taaki FCM ke liye token mile
    ride_before = None
    try:
        r = supabase.table("rides").select("*").eq("id", ride_id).execute()
        if r.data:
            ride_before = enrich_ride_with_driver(r.data[0])
    except:
        pass
    supabase.table("rides").update({"status": "cancelled"}).eq("id", ride_id).execute()
    try:
        supabase.table("driver_offers").delete().eq("ride_id", ride_id).execute()
    except:
        pass
    # 🔥 FIX: Rider ko cancelled bhejo + saare Drivers ko ride_taken bhejo
    try:
        if ride_before:
            ride_before["status"] = "cancelled"
            await notify_rider_ride_update(ride_id, ride_before, ws_type="cancelled")
        else:
            await manager.broadcast(ride_id, {"type": "cancelled", "status": "cancelled", "ride_id": ride_id})
        await manager.broadcast_ride_taken(ride_id)
    except Exception as e:
        print(f"cancel broadcast error {ride_id}: {e}")
    try:
        background_tasks.add_task(archive_and_delete_ride, ride_id)
    except:
        pass
    return {"success": True}



@app.put("/rides/{ride_id}/timeout")
async def timeout_ride(ride_id: int, background_tasks: BackgroundTasks):
    supabase.table("rides").update({"status":"timeout"}).eq("id", ride_id).execute()
    try:
        supabase.table("driver_offers").delete().eq("ride_id", ride_id).execute()
    except:
        pass
    # 🔥 FIX
    try:
        await manager.broadcast(ride_id, {"type": "timeout", "status": "timeout", "ride_id": ride_id})
        await manager.broadcast_ride_taken(ride_id)
    except:
        pass
    background_tasks.add_task(archive_and_delete_ride, ride_id)
    return {"success": True}



@app.post("/drivers/login")
async def driver_login(payload: DriverLoginRequest):
    raw_input = payload.phone or payload.mobile or payload.driver_id or payload.username or ""
    driver_input = str(raw_input).strip()
    password_input = str(payload.password or "").strip()
    if not driver_input:
        raise HTTPException(400, "Phone/ID required")
    print(f"LOGIN TRY: {driver_input}")
    try:
        # 🔥 3 Query की जगह सिर्फ 1 Query - or_ से तीनों में एक साथ ढूंढो
        res = supabase.table("drivers").select("*").or_(
            f"id.eq.{driver_input},driver_id.eq.{driver_input},phone.eq.{driver_input}"
        ).limit(1).execute()
        if not res.data:
            print(f"LOGIN FAIL: Driver not found {driver_input}")
            raise HTTPException(404, f"Driver not found: {driver_input}")
        driver = res.data[0]
    except HTTPException:
        raise
    except Exception as e:
        print(f"LOGIN DB ERROR: {e}")
        raise HTTPException(503, "Server Busy - Thodi der baad try karo")
    if str(driver.get('password','')).strip() != password_input:
        raise HTTPException(401, "Wrong password")
    # FCM Token update - इसको Background में करो, Login को मत रोको
    if payload.fcm_token:
        try:
            supabase.table("drivers").update({
                "fcm_token": payload.fcm_token,
                "is_online": True
            }).eq("id", driver['id']).execute()
        except Exception as e:
            print(f"FCM update error: {e}")
    print(f"LOGIN SUCCESS: {driver['id']}")
    return driver




@app.get("/maps/directions")
async def get_directions_secure(origin: str = Query(...), dest: str = Query(...)):
    # origin = "26.9124,75.7873" (lat,lng)
    # dest = "26.8500,75.8000" (lat,lng)
    try:
        # --- STEP 1: OSRM (FREE) TRY KARO ---
        o_lat, o_lng = origin.split(',')
        d_lat, d_lng = dest.split(',')
        # OSRM को lng,lat चाहिए होता है, lat,lng नहीं
        osrm_url = f"https://router.project-osrm.org/route/v1/driving/{o_lng.strip()},{o_lat.strip()};{d_lng.strip()},{d_lat.strip()}?overview=full&geometries=polyline"
        async with httpx.AsyncClient(timeout=10, http2=False) as client:
            r = await client.get(osrm_url)
            data = r.json()
            if data.get("code") == "Ok" and data.get("routes"):
                route = data["routes"][0]
                # OSRM distance मीटर में देता है
                dist_m = route["distance"]
                dura_s = route["duration"]
                return {
                    "points": route["geometry"], # यही polyline है
                    "distance_text": f"{dist_m/1000:.1f} km",
                    "distance_value": int(dist_m),
                    "duration_text": f"{int(dura_s/60)} mins",
                    "source": "osrm" # चेक करने के लिए कि OSRM से आया
                }
    except Exception as e:
        print(f"OSRM Fail: {e}, अब Google पर जा रहे हैं")
    # --- STEP 2: अगर OSRM फेल हो गया तो ही Google (PAID) पर जाओ ---
    if not GOOGLE_MAPS_API_KEY:
        raise HTTPException(500, "GOOGLE_MAPS_API_KEY not set")
    url = f"https://maps.googleapis.com/maps/api/directions/json?origin={origin}&destination={dest}&key={GOOGLE_MAPS_API_KEY}&language=en&overview=full"
    async with httpx.AsyncClient(timeout=15, http2=False) as client:
        r = await client.get(url)
        data = r.json()
        if data.get("status") == "OK":
            route = data["routes"][0]
            leg = route["legs"][0]
            return {
                "points": route["overview_polyline"]["points"], 
                "distance_text": leg["distance"]["text"], 
                "distance_value": leg["distance"]["value"], 
                "duration_text": leg["duration"]["text"],
                "source": "google"
            }
        else:
            raise HTTPException(400, f"Google: {data.get('status')}")



@app.put("/drivers/{driver_id}/location")
async def update_driver_location(driver_id: str, data: dict):
    lat = data.get("latitude")
    lng = data.get("longitude")
    if lat is None or lng is None:
        return {"ok": False}

    # ✅ पुरानी लोकेशन से दूरी निकालकर actual_km में जोड़ना
    # और नई लोकेशन लिखना, दोनों इसी एक call में होगा
    supabase.rpc("update_driver_location_km", {
        "p_driver_id": driver_id,
        "p_lat": lat,
        "p_lng": lng,
    }).execute()

    return {"ok": True}


@app.get("/rides/pending/list")
def pending_rides(vehicle_type: str = Query(None), driver_id: str = Query(None), driver_lat: float = Query(None), driver_lng: float = Query(None)):
    if not driver_id:
        raise HTTPException(400, "driver_id required")
    
    # 🔥 FIX: d_res को पहले None कर दिया ताकि UnboundLocalError न आए
    d_res = None
    try:
        d_res = supabase.table("drivers").select("current_latitude, current_longitude, vehicle_type, status, is_active, is_online").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
    except Exception as e:
        print(f"Driver fetch error: {e}")
        raise HTTPException(500, "Database error")

    if not d_res or not d_res.data:
        raise HTTPException(404, "Driver not found")
    
    drv = d_res.data[0]
    drv_status = str(drv.get("status") or "").lower().strip()
    if drv_status not in ["", "null", "none", "ok", "available", "free"]:
        return []  # driver busy है तो कोई ride मत दिखाओ
    
    if drv.get("is_active") == False or drv.get("is_online") == False:
        return []
    
    d_lat = driver_lat if driver_lat is not None else drv.get("current_latitude")
    d_lng = driver_lng if driver_lng is not None else drv.get("current_longitude")
    d_vehicle = (vehicle_type or drv.get("vehicle_type") or "").strip()
    
    # अब Vehicle Table से Range
    driver_range = get_range_from_vehicle_table(d_vehicle)
    
    q = supabase.table("rides").select("*").in_("status",["pending","searching"]).order("id", desc=True).limit(50)
    if d_vehicle:
        q = q.eq("vehicle_type", d_vehicle)
    
    rides = q.execute().data or []
    
    if d_lat is None or d_lng is None:
        return []
    
    filtered = []
    for ride in rides:
        try:
            p_lat = float(ride.get("pickup_lat", 0))
            p_lng = float(ride.get("pickup_lng", 0))
            if p_lat==0 or p_lng==0:
                continue
            dist = haversine(float(d_lat), float(d_lng), p_lat, p_lng)
            if dist <= float(driver_range):
                ride["distance_from_driver"] = round(dist, 2)
                ride.pop("otp", None)
                filtered.append(ride)
        except:
            continue
    
    filtered.sort(key=lambda x: x.get("distance_from_driver", 999))
    return filtered




@app.get("/vehicles")
def get_vehicles(country_code: str = Query(None), name: str = Query(None)):
    try:
        q = supabase.table("vehicles").select("*").order("name", desc=False)
        if name:
            q = q.ilike("name", name)
        if country_code:
            q = q.eq("country_code", country_code.lower())
        res = q.execute()
        print(f"VEHICLES: country={country_code} found={len(res.data or [])}")
        return res.data or []
    except Exception as e:
        print(f"vehicles error {e}")
        return []

@app.get("/rides/ongoing/{user_id}")
def get_ongoing(user_id: str):
    res = supabase.table("rides").select("*").eq("user_id", user_id).in_("status", ["pending","searching","accepted","started","arrived","rider_accepted","complete_pending"]).order("id", desc=True).limit(1).execute()
    if not res.data:
        return None
    return enrich_ride_with_driver(res.data[0])

@app.post("/rides")
def create_ride(payload: RideCreateRequest, background_tasks: BackgroundTasks, user_id: str = Query(...)):
    print(f"🔥 create_ride START user={user_id} country={payload.country_code} fare={payload.fare}")
    token, clean_id = generate_stringee_token(user_id, "new")
    raw_type = payload.trip_type.lower()
    if "pool_parcel" in raw_type or "pool parcel" in raw_type:
        final_trip = "pool_parcel"
    elif "parcel" in raw_type:
        final_trip = "parcel"
    elif "pool" in raw_type:
        final_trip = "pool"
    else:
        final_trip = "ride"
    # --- 1. COUNTRY + CURRENCY countries टेबल से ---
    country_code = (payload.country_code or "IN").upper()
    country_name = payload.country or "India"
    currency_symbol = "₹"
    currency_code = "INR"
    try:
        c_res = supabase.table("countries").select("*").eq("code", country_code).limit(1).execute()
        if c_res.data:
            country_name = c_res.data[0].get("name") or country_name
            currency_symbol = c_res.data[0].get("currency_symbol") or currency_symbol
            currency_code = c_res.data[0].get("currency_code") or currency_code
    except Exception as e:
        print(f"country fetch error {e}")
    # --- 2. VEHICLE - नाम + country_code दोनों से ---
    v_res = supabase.table("vehicles").select("*").ilike("name", payload.vehicle_type).eq("country_code", country_code).limit(1).execute()
    if not v_res.data:
        v_res = supabase.table("vehicles").select("*").ilike("name", payload.vehicle_type).ilike("country_code", country_code).limit(1).execute()
    if not v_res.data:
        v_res = supabase.table("vehicles").select("*").ilike("name", payload.vehicle_type).limit(1).execute()
    vehicle_row = v_res.data[0] if v_res.data else {}
    # --- 3. FARE - राइडर ऐप से आया हुआ, बैकएंड दोबारा कैलकुलेट नहीं करेगा ---
    correct_fare = float(payload.fare or 0)
    max_seats = int(vehicle_row.get("max_pool_seats") or 3)
    seats_needed = int(payload.seats or 1)
    if seats_needed < 1:
        seats_needed = 1
    if seats_needed > max_seats:
        seats_needed = max_seats
    pool_group_id = f"POOL_{uuid.uuid4().hex[:6].upper()}" if final_trip == "pool" else None
    if final_trip == "pool":
        try:
            active_pools = supabase.table("rides").select("pool_group_id, pickup_lat, pickup_lng, drop_lat, drop_lng").eq("trip_type", "pool").in_("status", ["pending", "accepted", "started", "searching"]).eq("vehicle_type", payload.vehicle_type).limit(30).execute().data or []
            found_group = None
            for p in active_pools:
                gid = p.get("pool_group_id")
                if not gid:
                    continue
                try:
                    d_pick = haversine(payload.pickup_lat, payload.pickup_lng, float(p["pickup_lat"]), float(p["pickup_lng"]))
                    d_drop = haversine(payload.drop_lat, payload.drop_lng, float(p["drop_lat"]), float(p["drop_lng"]))
                    if d_pick <= 2.0 and d_drop <= 5.0:
                        group_rides = supabase.table("rides").select("seats_booked").eq("pool_group_id", gid).in_("status", ["pending", "accepted", "started", "searching"]).execute().data or []
                        booked = sum([int(r.get("seats_booked") or 1) for r in group_rides])
                        left = max_seats - booked
                        if left >= seats_needed:
                            found_group = gid
                            break
                except:
                    continue
            if found_group:
                pool_group_id = found_group
        except Exception as e:
            print(f"Pool seat check error {e}")
    final_pickup_hi = payload.pickup_address_hi or payload.pickup_address
    final_drop_hi = payload.drop_address_hi or payload.drop_address
    is_multi = bool(payload.is_multi_day)
    per_km_used = payload.per_km_used
    min_km_used = payload.min_km_used
    night_per_night = payload.night_charge_per_night
    if is_multi:
           # Flutter se nahi aaya to vehicles table se lo
          if per_km_used is None:
                per_km_used = vehicle_row.get("multi_day_per_km") or vehicle_row.get("fare_per_km") or 20
          if min_km_used is None:
                min_km_used = vehicle_row.get("multi_day_min_km") or 250
          if night_per_night is None:
                night_per_night = vehicle_row.get("night_charge_per_night") or 500
    ride_data = {
        "user_id": user_id,
        "pickup_lat": payload.pickup_lat,
        "pickup_lng": payload.pickup_lng,
        "drop_lat": payload.drop_lat,
        "drop_lng": payload.drop_lng,
        "pickup_address": payload.pickup_address,
        "drop_address": payload.drop_address,
        "pickup_address_hi": final_pickup_hi,
        "drop_address_hi": final_drop_hi,
        "vehicle_type": payload.vehicle_type,
        "distance": payload.distance,
        "fare": correct_fare,
        "trip_type": final_trip,
        "status": "pending",
        "otp": payload.otp,
        "currency": currency_symbol,
        "currency_symbol": currency_symbol,
        "currency_code": currency_code,
        "fare_currency": currency_code,
        "country": country_name,
        "country_code": country_code,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "scheduled_time": payload.scheduled_time,
        "stringee_token": token,
        "stringee_user_id": clean_id,
        "pool_group_id": pool_group_id,
        "is_pool_ride": final_trip == "pool",
        "passenger_status": "waiting",
        "seats_booked": seats_needed,
        "total_seats": max_seats if final_trip == "pool" else 1,
        "max_pool_seats": max_seats if final_trip == "pool" else None,
        "rider_name": payload.rider_name,
        "rider_phone": payload.rider_phone,
        "fcm_token": payload.fcm_token or payload.rider_fcm_token,
        "rider_fcm_token": payload.rider_fcm_token or payload.fcm_token,
        "is_multi_day": is_multi,
        "parcel_photo_url": payload.parcel_photo_url or payload.parcel_photo,
        "parcel_photo": payload.parcel_photo or payload.parcel_photo_url,
        "rider_id": payload.rider_id,
        "device_id": payload.device_id,
        "drop_phone": payload.drop_phone,
        "remark": (payload.remark or "").strip() or None,
        "waiting_minutes": int(payload.waiting_minutes or 0),
        "waiting_charge_per_minute": float(
            vehicle_row.get("waiting_charge_per_minute")
            or payload.waiting_charge_per_minute
            or 2
        ),
        "end_date": payload.end_date if is_multi else None,
        "total_days": int(payload.total_days or 1) if is_multi else 1,
        "total_nights": int(payload.total_nights or 0) if is_multi else 0,
        "per_km_used": float(per_km_used) if is_multi and per_km_used is not None else None,
        "min_km_used": float(min_km_used) if is_multi and min_km_used is not None else None,
        "night_charge_per_night": float(night_per_night) if is_multi and night_per_night is not None else None,
    }
    # Retry - Server disconnected वाले 500 से बचने के लिए
    res = None
    last_err = None
    for attempt in range(3):
        try:
            res = supabase.table("rides").insert(ride_data).execute()
            break
        except Exception as db_err:
            last_err = db_err
            print(f"❌ DB Insert Retry {attempt+1}: {db_err}")
            time.sleep(1)
    if not res or not res.data:
        raise HTTPException(500, f"Database Error: {str(last_err)}")
    new_ride = res.data[0]
    background_tasks.add_task(manager.broadcast_new_ride, new_ride)
    background_tasks.add_task(send_fcm_global, new_ride, payload.vehicle_type)
    print(f"✅ Ride Created ID: {new_ride.get('id')} {country_name} {currency_symbol}{correct_fare}")
    return new_ride






@app.put("/rides/{ride_id}/accept")
async def accept_ride(ride_id: int, driver_id: str=Query(...)):
    d_res = supabase.table("drivers").select("id,name,phone,vehicle_number,vehicle_type,photo_url").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
    if not d_res.data:
        raise HTTPException(404, "Driver not found")
    driver = d_res.data[0]
    driver_token, driver_clean_id = generate_stringee_token(driver["id"], str(ride_id))
    ride_update = {
        "driver_id": driver["id"],
        "status": "accepted",
        "driver_name": driver.get("name"),
        "driver_phone": driver.get("phone"),
        "vehicle_number": driver.get("vehicle_number"),
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "driver_stringee_token": driver_token,
        "driver_stringee_user_id": driver_clean_id
    }
    updated = supabase.table("rides").update(ride_update).eq("id",ride_id).in_("status",["pending","searching"]).execute()
    if not updated.data:
        raise HTTPException(409, "Already taken")
    try:
        supabase.table("driver_offers").delete().eq("ride_id", ride_id).execute()
    except:
        pass
    await manager.broadcast_ride_taken(ride_id)
    final_ride = enrich_ride_with_driver(updated.data[0])
    # 🔥 FIX: Rider ko WS + FCM bhejo - warna Rider ko pata hi nahi chalega
    await notify_rider_ride_update(ride_id, final_ride, ws_type="ride_accepted")
    return {"success":True, "ride":final_ride}

@app.put("/rides/{ride_id}/accept-pool")
async def accept_pool_along_route(ride_id: int, driver_id: str = Query(...), group_id: str = Query(...)):
    d_res = supabase.table("drivers").select("id,name,phone,vehicle_number,vehicle_type,photo_url").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
    if not d_res.data:
        raise HTTPException(404, "Driver not found")
    driver = d_res.data[0]
    group_rides = supabase.table("rides").select("seats_booked,total_seats,max_pool_seats").eq("pool_group_id", group_id).in_("status",["accepted","started"]).execute().data or []
    booked = sum([int(r.get("seats_booked") or 1) for r in group_rides])
    max_seats = int(group_rides[0].get("total_seats") or group_rides[0].get("max_pool_seats") or 4) if group_rides else 4
    driver_token, driver_clean_id = generate_stringee_token(driver["id"], str(ride_id))
    res = supabase.table("rides").update({
        "driver_id": driver["id"],
        "driver_name": driver.get("name"),
        "driver_phone": driver.get("phone"),
        "vehicle_number": driver.get("vehicle_number"),
        "vehicle_type": driver.get("vehicle_type"),
        "pool_group_id": group_id,
        "status": "accepted",
        "passenger_status": "waiting",
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "driver_stringee_token": driver_token,
        "driver_stringee_user_id": driver_clean_id
    }).eq("id", ride_id).in_("status",["pending","searching"]).execute()
    if not res.data:
        raise HTTPException(409, "Already taken or seat full")
    try:
        supabase.table("driver_offers").delete().eq("ride_id", ride_id).execute()
    except:
        pass
    final_ride = enrich_ride_with_driver(res.data[0])
    # 🔥 FIX: Pool Rider ko bhi WS + FCM
    await notify_rider_ride_update(ride_id, final_ride, ws_type="ride_accepted")
    return {"success": True, "ride": final_ride, "booked": booked + int(res.data[0].get("seats_booked") or 1), "total": max_seats}

@app.get("/rides/pool/along-route/{active_ride_id}")
def get_pool_rides_along_route(active_ride_id: int, driver_id: str = Query(...), driver_lat: float = Query(None), driver_lng: float = Query(None), farthest_drop_lat: float = Query(None), farthest_drop_lng: float = Query(None)):
    active_res = supabase.table("rides").select("*").eq("id", active_ride_id).eq("driver_id", driver_id).in_("status", ["accepted","started"]).execute()
    if not active_res.data:
        return []
    active = active_res.data[0]
    curr_lat = driver_lat if driver_lat is not None else float(active.get("pickup_lat",0))
    curr_lng = driver_lng if driver_lng is not None else float(active.get("pickup_lng",0))
    if farthest_drop_lat is not None and farthest_drop_lng is not None:
        a_drop_lat = farthest_drop_lat
        a_drop_lng = farthest_drop_lng
    else:
        group_id = active.get("pool_group_id")
        if group_id:
            group_active = supabase.table("rides").select("drop_lat,drop_lng,pickup_lat,pickup_lng").eq("pool_group_id", group_id).in_("status", ["accepted","started"]).execute().data or []
            max_dist = 0
            farthest_lat = float(active.get("drop_lat",0))
            farthest_lng = float(active.get("drop_lng",0))
            first_pick_lat = float(active.get("pickup_lat",0))
            first_pick_lng = float(active.get("pickup_lng",0))
            for g in group_active:
                try:
                    d_lat = float(g.get("drop_lat",0))
                    d_lng = float(g.get("drop_lng",0))
                    dist = haversine(first_pick_lat, first_pick_lng, d_lat, d_lng)
                    if dist > max_dist:
                        max_dist = dist
                        farthest_lat = d_lat
                        farthest_lng = d_lng
                except:
                    pass
            a_drop_lat = farthest_lat
            a_drop_lng = farthest_lng
        else:
            a_drop_lat = float(active.get("drop_lat",0))
            a_drop_lng = float(active.get("drop_lng",0))
    group_id = active.get("pool_group_id")
    v_res = supabase.table("vehicles").select("max_pool_seats").ilike("name", active.get("vehicle_type","")).limit(1).execute()
    max_seats = int(v_res.data[0].get("max_pool_seats") or 3) if v_res.data else 3
    group_rides = supabase.table("rides").select("seats_booked").eq("pool_group_id", group_id).in_("status",["accepted","started"]).execute().data or []
    booked = sum([int(r.get("seats_booked") or 1) for r in group_rides])
    seats_left = max_seats - booked
    if seats_left <= 0:
        return []
    pending_res = supabase.table("rides").select("*").eq("trip_type","pool").in_("status",["pending","searching"]).eq("vehicle_type", active.get("vehicle_type")).limit(30).execute()
    along = []
    for r in pending_res.data or []:
        try:
            seats_needed = int(r.get("seats_booked") or 1)
            if seats_needed > seats_left:
                continue
            n_lat = float(r.get("pickup_lat",0))
            n_lng = float(r.get("pickup_lng",0))
            ok, d_on = is_point_along_route(curr_lat, curr_lng, a_drop_lat, a_drop_lng, n_lat, n_lng, 3.0)
            if ok:
                r["distance_from_driver"] = round(haversine(curr_lat,curr_lng,n_lat,n_lng),2)
                r["dist_on_route"] = round(d_on,2)
                r["seats_left"] = seats_left
                r["seats_needed"] = seats_needed
                r["farthest_drop_lat"] = a_drop_lat
                r["farthest_drop_lng"] = a_drop_lng
                r.pop("otp",None)
                along.append(r)
        except:
            continue
    along.sort(key=lambda x: x.get("dist_on_route",999))
    return along[:8]

@app.post("/rides/{ride_id}/verify-otp")
async def verify_ride_otp(ride_id: int, payload: OtpVerifyRequest):
    res = supabase.table("rides").select("id,otp,status").eq("id", ride_id).execute()
    if not res.data:
        raise HTTPException(404, "Ride not found")
    if str(res.data[0].get("otp","")).strip()!= str(payload.otp).strip():
        raise HTTPException(400, "Galat OTP")
    supabase.table("rides").update({"status": "started","started_at": datetime.now(timezone.utc).isoformat(), "passenger_status": "onboard"}).eq("id", ride_id).execute()
    # 🔥 FIX: Rider ko batao Ride START ho gayi
    try:
        ride_res = supabase.table("rides").select("*").eq("id", ride_id).execute()
        if ride_res.data:
            ride_final = enrich_ride_with_driver(ride_res.data[0])
            await notify_rider_ride_update(ride_id, ride_final, ws_type="started")
    except Exception as e:
        print(f"verify-otp broadcast error {ride_id}: {e}")
    return {"success": True}



@app.get("/drivers/{driver_id}/active-ride")
def get_active_ride(driver_id: str):
    res = supabase.table("rides").select("*").eq("driver_id", driver_id).in_("status", ["accepted", "started", "arrived", "rider_accepted","complete_pending"]).order("id", desc=True).limit(10).execute()
    if res.data:
        enriched = [enrich_ride_with_driver(r) for r in res.data]
        for r in enriched:
           
            if r.get("status") == "complete_pending":
                return {"active": True, "rides": enriched, "ride": r}
            if r.get("status") == "rider_accepted":
                return {"active": True, "rides": enriched, "ride": r, "need_final_confirm": True}
        return {"active": True, "rides": enriched, "ride": enriched[0]}
    return {"active": False, "rides": [], "ride": None}

@app.websocket("/ws/drivers")
async def ws_drivers(ws: WebSocket, vehicle_type: str = Query(""), lat: float = Query(None), lng: float = Query(None), driver_id: str = Query(None)):
    drange = None
    db_vehicle = ""
    if driver_id:
        try:
            d_res = supabase.table("drivers").select("range, vehicle_type, current_latitude, current_longitude").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
            if d_res.data:
                row = d_res.data[0]
                drange = get_range_by_vehicle(row.get("vehicle_type"), row.get("range"))
                db_vehicle = row.get("vehicle_type","")
                if lat is None:
                    lat = row.get("current_latitude")
                if lng is None:
                    lng = row.get("current_longitude")
        except:
            pass
    if not vehicle_type:
        vehicle_type = db_vehicle
    await manager.connect_driver(ws, vehicle_type, lat, lng, drange, driver_id)
    try:
        while True:
            data = await ws.receive_text()
            try:
                j = json.loads(data)
                if j.get("type") == "location_update":
                    nlat = j.get("lat") or j.get("latitude")
                    nlng = j.get("lng") or j.get("longitude")
                    if nlat and nlng and driver_id:
                        manager.update_driver_location(driver_id, float(nlat), float(nlng))
                        try:
                            await asyncio.to_thread(lambda: supabase.table("drivers").update({
                                "current_latitude": float(nlat),
                                "current_longitude": float(nlng),
                                "last_seen": datetime.now(timezone.utc).isoformat(),
                                "updated_at": datetime.now(timezone.utc).isoformat(),
                                "is_online": True,
                            }).or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").execute())
                            print(f"WS LOCATION {driver_id} -> {nlat},{nlng}")
                        except Exception as e:
                            print(f"ws location save error {e}")
            except Exception:
                pass
    except WebSocketDisconnect:
        print(f"WS Disconnect: {driver_id}")
        manager.disconnect_driver(ws)
    except Exception as e:
        print(f"WS Error {driver_id}: {e}")
        manager.disconnect_driver(ws)







@app.websocket("/ws/ride/{ride_id}")
async def ws_ride(ws: WebSocket, ride_id: int):
    await manager.connect(ride_id, ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ride_id, ws)

@app.get("/admin/archived")
def get_archived():
    try:
        res = supabase.table("rides_archive").select("*").order("archived_at", desc=True).limit(100).execute()
        return res.data
    except Exception as e:
        return {"error": str(e)}

@app.get("/rides/{ride_id}/driver-location")
def get_driver_location_for_ride(ride_id: int):
    try:
        ride_res = supabase.table("rides").select("driver_id").eq("id", ride_id).execute()
        if not ride_res.data:
            raise HTTPException(404, "Ride not found")
        driver_id = ride_res.data[0].get("driver_id")
        if not driver_id:
            return {"lat": None, "lng": None, "current_latitude": None, "current_longitude": None}
        d_res = supabase.table("drivers").select("id,current_latitude,current_longitude,last_seen,photo_url").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
        if not d_res.data:
            raise HTTPException(404, "Driver not found")
        d = d_res.data[0]
        lat = d.get("current_latitude")
        lng = d.get("current_longitude")
        return {"driver_id": driver_id,"lat": lat,"lng": lng,"current_latitude": lat,"current_longitude": lng,"latitude": lat,"longitude": lng,"last_seen": d.get("last_seen"),"driver_photo": d.get("photo_url"),"photo_url": d.get("photo_url")}
    except HTTPException:
        raise
    except Exception as e:
        print(f"driver-location error {e}")
        raise HTTPException(500, str(e))


@app.get("/rides/{ride_id}/with-driver-location")
def get_ride_with_driver_location(ride_id: int):
    res = supabase.table("rides").select("*").eq("id", ride_id).execute()
    if not res.data:
        raise HTTPException(404, "Ride not found")
    ride = enrich_ride_with_driver(res.data[0])
    driver_id = ride.get("driver_id")
    if driver_id:
        try:
            d_res = supabase.table("drivers").select("current_latitude,current_longitude").or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").limit(1).execute()
            if d_res.data:
                d = d_res.data[0]
                ride["driver_current_latitude"] = d.get("current_latitude")
                ride["driver_current_longitude"] = d.get("current_longitude")
                ride["current_latitude"] = d.get("current_latitude")
                ride["current_longitude"] = d.get("current_longitude")
                ride["driver_lat"] = d.get("current_latitude")
                ride["driver_lng"] = d.get("current_longitude")
        except:
            pass
    return ride

@app.get("/rides/pool/group/{group_id}/complete")
async def complete_pool_group(group_id: str, driver_id: str = Query(None), background_tasks: BackgroundTasks = None):
    try:
        res = supabase.table("rides").select("*").eq("pool_group_id", group_id).in_("status", ["accepted","started","arrived","pending","searching"]).execute()
        rides = res.data or []
        if not rides:
            return {"success": True, "message": "Already completed"}
        for r in rides:
            rid = int(r["id"])
            # 🔥 FIX: Har rider ko alag-alag uske ride_id par broadcast karo
            try:
                ride_final = enrich_ride_with_driver(dict(r))
                ride_final["status"] = "completed"
                await notify_rider_ride_update(rid, ride_final, ws_type="completed")
            except Exception as e:
                print(f"group complete broadcast error {rid}: {e}")
            supabase.table("rides").update({"status": "completed","passenger_status": "dropped","completed_at": datetime.now(timezone.utc).isoformat()}).eq("id", rid).execute()
            if background_tasks:
                background_tasks.add_task(archive_and_delete_ride, rid)
        return {"success": True, "completed_count": len(rides), "group_id": group_id}
    except Exception as e:
        print(f"Group Complete Error {e}")
        raise HTTPException(500, str(e))


@app.get("/admin/drivers")
def get_all_drivers_admin():
    try:
        res = supabase.table("drivers").select("*").order("id", desc=False).execute()
        return res.data or []
    except Exception as e:
        return {"error": str(e)}

@app.post("/admin/drivers")
def create_driver_admin(payload: dict):
    try:
        if "driver_id" not in payload and "id" in payload:
            payload["driver_id"] = payload["id"]
        if "id" not in payload and "driver_id" in payload:
            payload["id"] = payload["driver_id"]
        if "is_active" not in payload:
            payload["is_active"] = True
        if "is_online" not in payload:
            payload["is_online"] = True
        res = supabase.table("drivers").insert(payload).execute()
        return res.data
    except Exception as e:
        raise HTTPException(400, str(e))

@app.put("/admin/drivers/{driver_id}")
def update_driver_admin(driver_id: str, payload: dict):
    try:
        payload.pop("id", None)
        res = supabase.table("drivers").update(payload).or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").execute()
        return res.data or {"success": True}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.put("/admin/drivers/{driver_id}/pause")
def pause_driver_admin(driver_id: str, payload: dict):
    try:
        is_active = payload.get("is_active", True)
        update_data = {"is_active": is_active, "is_online": is_active}
        res = supabase.table("drivers").update(update_data).or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").execute()
        if not is_active:
            manager.driver_connections = [d for d in manager.driver_connections if d.get("driver_id") != driver_id]
        return {"success": True, "is_active": is_active}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.delete("/admin/drivers/{driver_id}")
def delete_driver_admin(driver_id: str):
    try:
        supabase.table("drivers").delete().or_(f"id.eq.{driver_id},driver_id.eq.{driver_id}").execute()
        return {"success": True}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/admin/vehicles")
def create_vehicle_admin(payload: dict):
    try:
        res = supabase.table("vehicles").insert(payload).execute()
        return res.data
    except Exception as e:
        raise HTTPException(400, str(e))

@app.put("/admin/vehicles/{vid}")
def update_vehicle_admin(vid: str, payload: dict):
    try:
        res = supabase.table("vehicles").update(payload).eq("id", vid).execute()
        if not res.data:
            try:
                int_vid = int(vid)
                res = supabase.table("vehicles").update(payload).eq("id", int_vid).execute()
            except:
                res = supabase.table("vehicles").update(payload).eq("name", vid).execute()
        return res.data or {"success": True}
    except Exception as e:
        return {"error": str(e)}

@app.delete("/admin/vehicles/{vid}")
def delete_vehicle_admin(vid: str):
    try:
        supabase.table("vehicles").delete().eq("id", vid).execute()
    except:
        try:
            supabase.table("vehicles").delete().eq("name", vid).execute()
        except Exception as e:
            raise HTTPException(400, str(e))
    return {"success": True}

@app.get("/admin/rides/all")
def get_all_rides_admin(status: str = Query(None), limit: int = Query(100)):
    try:
        q = supabase.table("rides").select("*").order("id", desc=True).limit(limit)
        if status and status != "all":
            q = q.eq("status", status)
        res = q.execute()
        rides = res.data or []
        enriched = []
        for r in rides:
            if r.get("driver_id"):
                r = enrich_ride_with_driver(r)
            enriched.append(r)
        return enriched
    except Exception as e:
        return {"error": str(e)}

class CallNotifyRequest(BaseModel):
    rider_user_id: str
    driver_name: str
    driver_id: str
@app.post("/rides/{ride_id}/notify-call")
def notify_rider_for_call(ride_id: int, payload: CallNotifyRequest):
    """
    Driver Call करने से पहले ये API Call करेगा
    """
    try:
        success = send_rider_call_fcm(
            rider_user_id=payload.rider_user_id,
            driver_name=payload.driver_name,
            driver_id=payload.driver_id,
            ride_id=ride_id
        )
        if success:
            return {"success": True, "message": "Call FCM sent to rider"}
        else:
            return {"success": False, "message": "Rider FCM token not found, but call can continue via Stringee"}
    except Exception as e:
        print(f"notify-call error {e}")
        return {"success": False, "error": str(e)}

class UserFcmRequest(BaseModel):
    user_id: str
    fcm_token: str
    device_id: Optional[str] = None
@app.post("/users/fcm")
def save_user_fcm(payload: UserFcmRequest):
    try:
        uid = payload.user_id or payload.device_id
        if not uid:
            raise HTTPException(400, "user_id required")
        # Check if user exists
        existing = supabase.table("users").select("id").eq("device_id", uid).limit(1).execute()
        if existing.data:
            supabase.table("users").update({
                "fcm_token": payload.fcm_token,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }).eq("device_id", uid).execute()
        else:
            # Try by user_id
            existing2 = supabase.table("users").select("id").eq("user_id", uid).limit(1).execute()
            if existing2.data:
                supabase.table("users").update({
                    "fcm_token": payload.fcm_token
                }).eq("user_id", uid).execute()
            else:
                # Insert new
                supabase.table("users").insert({
                    "device_id": uid,
                    "user_id": uid,
                    "fcm_token": payload.fcm_token,
                    "created_at": datetime.now(timezone.utc).isoformat()
                }).execute()
        print(f"✅ Rider FCM saved: {uid}")
        return {"success": True}
    except Exception as e:
        print(f"User FCM save error: {e}")
        return {"success": False, "error": str(e)}


@app.get("/admin/stats")
def get_admin_stats():
    try:
        pending = supabase.table("rides").select("id", count="exact").eq("status", "pending").execute()
        searching = supabase.table("rides").select("id", count="exact").eq("status", "searching").execute()
        accepted = supabase.table("rides").select("id", count="exact").in_("status", ["accepted","started","rider_accepted"]).execute()
        drivers = supabase.table("drivers").select("id", count="exact").execute()
        active_drivers = supabase.table("drivers").select("id", count="exact").eq("is_active", True).execute()
        vehicles = supabase.table("vehicles").select("id", count="exact").execute()
        archived = supabase.table("rides_archive").select("id", count="exact").execute()
        return {
            "pending_rides": pending.count or 0,
            "searching_rides": searching.count or 0,
            "active_rides": accepted.count or 0,
            "total_drivers": drivers.count or 0,
            "active_drivers": active_drivers.count or 0,
            "total_vehicles": vehicles.count or 0,
            "completed_rides": archived.count or 0,
        }
    except Exception as e:
        return {"error": str(e)}

@app.post("/rides/{ride_id}/notify-driver-call")
async def notify_driver_for_call(ride_id: int, payload: dict):
    try:
        r_res = supabase.table("rides").select("driver_id, driver_stringee_token, user_id").eq("id", ride_id).execute()
        if not r_res.data:
            raise HTTPException(404, "Ride not found")
        ride = r_res.data[0]
        driver_id = ride.get("driver_id")
        driver_token = ride.get("driver_stringee_token")
        rider_user_id = payload.get("rider_user_id") or ride.get("user_id") or ""
        rider_name = payload.get("rider_name") or "Rider"
        if not driver_id:
            return {"success": False, "message": "No driver assigned yet"}
        success = send_driver_call_fcm(
            driver_id=str(driver_id),
            rider_name=rider_name,
            rider_user_id=str(rider_user_id),
            ride_id=ride_id,
            driver_stringee_token=driver_token or "",
        )
        if success:
            await asyncio.sleep(3)
        return {"success": success}
    except HTTPException:
        raise
    except Exception as e:
        print(f"notify-driver-call error {e}")
        return {"success": False, "error": str(e)}

import re
import urllib.request
from urllib.parse import unquote

@app.get("/resolve-link")
def resolve_link(url: str):
    try:
        # ✅ redirect follow मत करो, सिर्फ़ Location header लो
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        final = url
        for i in range(6):
            req = urllib.request.Request(final, headers={
                "User-Agent": "Mozilla/5.0 (Linux; Android 13; moto g52) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120.0 Mobile Safari/537.36",
                "Accept-Language": "en-IN,en;q=0.9",
            })
            try:
                with opener.open(req, timeout=10) as r:
                    print("RESOLVE", i, r.status, final)
                    break
            except urllib.error.HTTPError as e:
                loc = e.headers.get("Location")
                print("RESOLVE", i, e.code, "loc=", loc)
                if not loc:
                    break          # 403 आया तो पिछला final ही रखो
                from urllib.parse import urljoin
                final = urljoin(final, loc)
                if re.search(r"!3d-?\d|@-?\d|[?&]q=-?\d", final):
                    break          # lat,lng मिल गया, आगे मत जाओ
        print("RESOLVE final:", final)
        s = unquote(final)
        pats = [
            r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)",
            r"@(-?\d+\.\d+),(-?\d+\.\d+)",
            r"[?&]q=(-?\d+\.\d+),(-?\d+\.\d+)",
            r"[?&]ll=(-?\d+\.\d+),(-?\d+\.\d+)",
            r"/(-?\d+\.\d+),(-?\d+\.\d+)",
        ]
        for p in pats:
            m = re.search(p, s)
            if m:
                return {"ok": True, "final_url": final,
                        "lat": float(m.group(1)), "lng": float(m.group(2))}
        return {"ok": True, "final_url": final, "lat": None, "lng": None}
    except Exception as e:
        print("RESOLVE error:", e)
        return {"ok": False, "error": str(e)}