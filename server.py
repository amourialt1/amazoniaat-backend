import certifi
from fastapi import FastAPI, APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional
import uuid
import cloudinary
import cloudinary.uploader
from datetime import datetime, timedelta
import bcrypt
import jwt
from bson import ObjectId

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url, tlsCAFile=certifi.where())
db = client[os.environ['DB_NAME']]

# Cloudinary Configuration
cloudinary.config(
    cloud_name=os.getenv('CLOUDINARY_CLOUD_NAME'),
    api_key=os.getenv('CLOUDINARY_API_KEY'),
    api_secret=os.getenv('CLOUDINARY_API_SECRET')
)

# JWT Configuration
JWT_SECRET = os.getenv('JWT_SECRET', 'your-secret-key-change-in-production')
JWT_ALGORITHM = 'HS256'
JWT_EXPIRATION_HOURS = 24 * 7  # 7 days

# Create the main app
app = FastAPI()
api_router = APIRouter(prefix="/api")
security = HTTPBearer()

# ============= MODELS =============

class UserSignup(BaseModel):
    email: EmailStr
    password: str
    name: str
    phone: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    phone: str
    created_at: datetime

class AuthResponse(BaseModel):
    token: str
    user: UserResponse

class ProductCreate(BaseModel):
    title: str
    description: str
    price: float
    condition: str
    category: str
    subcategory: Optional[str] = None
    item: Optional[str] = None
    photos: List[str]
    is_bundle: bool = False
    bundle_items: Optional[List[str]] = None
    original_price: Optional[float] = None

class ProductResponse(BaseModel):
    id: str
    title: str
    description: str
    price: float
    condition: str
    category: str
    subcategory: Optional[str] = None
    item: Optional[str] = None
    photos: List[str]
    seller_id: str
    seller_name: str
    seller_phone: str
    status: str
    created_at: datetime
    is_bundle: bool = False
    bundle_items: Optional[List[str]] = None
    original_price: Optional[float] = None

class OrderCreate(BaseModel):
    product_id: str

class CombinedOrderCreate(BaseModel):
    product_ids: List[str]

class OrderResponse(BaseModel):
    id: str
    product_id: str
    product_title: str
    product_image: Optional[str] = None
    buyer_id: str
    buyer_name: str
    buyer_phone: str
    buyer_email: str
    seller_id: str
    seller_name: str
    seller_phone: str
    status: str
    created_at: datetime

class CombinedOrderResponse(BaseModel):
    id: str
    product_ids: List[str]
    product_titles: List[str]
    items_total: float
    shipping_fee: float
    grand_total: float
    buyer_id: str
    buyer_name: str
    buyer_phone: str
    buyer_email: str
    seller_id: str
    seller_name: str
    seller_phone: str
    status: str
    created_at: datetime

class MessageCreate(BaseModel):
    conversation_id: str
    receiver_id: str
    product_id: str
    message_text: str

class MessageResponse(BaseModel):
    id: str
    conversation_id: str
    product_id: str
    sender_id: str
    sender_name: str
    receiver_id: str
    message_text: str
    timestamp: datetime
    read_status: bool

class ImageUpload(BaseModel):
    image: str

class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    phone: str
    new_password: str

# ============= HELPER FUNCTIONS =============

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))

def create_jwt_token(user_id: str) -> str:
    expiration = datetime.utcnow() + timedelta(hours=JWT_EXPIRATION_HOURS)
    payload = {'user_id': user_id, 'exp': expiration}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def decode_jwt_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Token expired')
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid token')

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    payload = decode_jwt_token(token)
    user_id = payload.get('user_id')
    user = await db.users.find_one({'_id': ObjectId(user_id)})
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='User not found')
    return user

def _product_to_response(product: dict, seller: Optional[dict]) -> ProductResponse:
    return ProductResponse(
        id=str(product['_id']),
        title=product['title'],
        description=product['description'],
        price=product['price'],
        condition=product['condition'],
        category=product['category'],
        subcategory=product.get('subcategory'),
        item=product.get('item'),
        photos=product['photos'],
        seller_id=product['seller_id'],
        seller_name=seller['name'] if seller else 'Unknown',
        seller_phone=seller['phone'] if seller else '',
        status=product['status'],
        created_at=product['created_at'],
        is_bundle=bool(product.get('is_bundle', False)),
        bundle_items=product.get('bundle_items') or [],
        original_price=product.get('original_price'),
    )

# ============= AUTH ENDPOINTS =============

@api_router.post("/auth/signup", response_model=AuthResponse)
async def signup(user_data: UserSignup):
    existing_user = await db.users.find_one({'email': user_data.email})
    if existing_user:
        raise HTTPException(status_code=400, detail='Email already registered')
    
    user_doc = {
        '_id': ObjectId(),
        'email': user_data.email,
        'password_hash': hash_password(user_data.password),
        'name': user_data.name,
        'phone': user_data.phone,
        'created_at': datetime.utcnow()
    }
    await db.users.insert_one(user_doc)
    token = create_jwt_token(str(user_doc['_id']))
    
    user_response = UserResponse(
        id=str(user_doc['_id']),
        email=user_doc['email'],
        name=user_doc['name'],
        phone=user_doc['phone'],
        created_at=user_doc['created_at']
    )
    return AuthResponse(token=token, user=user_response)

@api_router.post("/auth/login", response_model=AuthResponse)
async def login(user_data: UserLogin):
    user = await db.users.find_one({'email': user_data.email})
    if not user or not verify_password(user_data.password, user['password_hash']):
        raise HTTPException(status_code=401, detail='Invalid credentials')
    
    token = create_jwt_token(str(user['_id']))
    user_response = UserResponse(
        id=str(user['_id']),
        email=user['email'],
        name=user['name'],
        phone=user['phone'],
        created_at=user['created_at']
    )
    return AuthResponse(token=token, user=user_response)

@api_router.get("/auth/me", response_model=UserResponse)
async def get_me(current_user = Depends(get_current_user)):
    return UserResponse(
        id=str(current_user['_id']),
        email=current_user['email'],
        name=current_user['name'],
        phone=current_user['phone'],
        created_at=current_user['created_at']
    )

@api_router.post("/auth/forgot-password")
async def forgot_password(req: ForgotPasswordRequest):
    user = await db.users.find_one({"email": req.email, "phone": req.phone})
    if not user:
        raise HTTPException(status_code=404, detail='البيانات غير صحيحة')
    
    hashed = hash_password(req.new_password)
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hashed}})
    
    return {"message": "تم تغيير كلمة المرور بنجاح"}

# ============= FAVORITES ENDPOINTS =============

@api_router.get("/auth/favorites", response_model=List[ProductResponse])
async def get_my_favorites(current_user: dict = Depends(get_current_user)):
    fav_ids = current_user.get("favorites", [])
    if not fav_ids:
        return []
    
    object_ids = [ObjectId(pid) for pid in fav_ids if ObjectId.is_valid(pid)]
    products = await db.products.find({"_id": {"$in": object_ids}}).to_list(100)
    
    result = []
    for p in products:
        seller = await db.users.find_one({'_id': ObjectId(p['seller_id'])})
        result.append(_product_to_response(p, seller))
    return result

@api_router.put("/auth/favorites/{product_id}")
async def toggle_favorite(product_id: str, current_user: dict = Depends(get_current_user)):
    user_id = current_user["_id"]
    user = await db.users.find_one({"_id": user_id})
    favorites = user.get("favorites", [])
    
    if product_id in favorites:
        favorites.remove(product_id)
    else:
        favorites.append(product_id)
        
    await db.users.update_one({"_id": user_id}, {"$set": {"favorites": favorites}})
    
    updated_user = await db.users.find_one({"_id": user_id})
    updated_user["id"] = str(updated_user["_id"])
    del updated_user["_id"]
    if "password_hash" in updated_user:
        del updated_user["password_hash"]
        
    return {"user": updated_user}

# ============= PRODUCT ENDPOINTS =============

@api_router.post("/products", response_model=ProductResponse)
async def create_product(product_data: ProductCreate, current_user = Depends(get_current_user)):
    product_doc = {
        '_id': ObjectId(),
        'title': product_data.title,
        'description': product_data.description,
        'price': product_data.price,
        'condition': product_data.condition,
        'category': product_data.category,
        'subcategory': product_data.subcategory,
        'item': product_data.item,
        'photos': product_data.photos,
        'seller_id': str(current_user['_id']),
        'status': 'active',
        'created_at': datetime.utcnow(),
        'is_bundle': product_data.is_bundle,
        'bundle_items': product_data.bundle_items or [],
        'original_price': product_data.original_price,
    }
    await db.products.insert_one(product_doc)
    
    return ProductResponse(
        id=str(product_doc['_id']),
        title=product_doc['title'],
        description=product_doc['description'],
        price=product_doc['price'],
        condition=product_doc['condition'],
        category=product_doc['category'],
        subcategory=product_doc['subcategory'],
        item=product_doc['item'],
        photos=product_doc['photos'],
        seller_id=product_doc['seller_id'],
        seller_name=current_user['name'],
        seller_phone=current_user['phone'],
        status=product_doc['status'],
        created_at=product_doc['created_at'],
        is_bundle=product_doc['is_bundle'],
        bundle_items=product_doc['bundle_items'],
        original_price=product_doc['original_price'],
    )

# 🌟 هنا السر: ضبطنا دالة المنتجات عشان تجيب البائعين دفعة وحدة (مهم جداً لسرعة التطبيق)
@api_router.get("/products", response_model=List[ProductResponse])
async def get_products(
    category: Optional[str] = None,
    subcategory: Optional[str] = None,
    item: Optional[str] = None,
    condition: Optional[str] = None,
    search: Optional[str] = None,
    status: Optional[str] = "active"
):
    query = {}
    if status:
        query['status'] = status
    if category:
        query['category'] = category
    if subcategory:
        query['subcategory'] = subcategory
    if item:
        query['item'] = item
    if condition:
        query['condition'] = condition
    if search:
        query['$or'] = [
            {'title': {'$regex': search, '$options': 'i'}},
            {'description': {'$regex': search, '$options': 'i'}}
        ]
    
    products = await db.products.find(query).sort('created_at', -1).to_list(100)
    
    if not products:
        return []
    
    seller_ids = list(set(p['seller_id'] for p in products))
    seller_object_ids = [ObjectId(sid) for sid in seller_ids]
    
    sellers_list = await db.users.find({"_id": {"$in": seller_object_ids}}).to_list(len(seller_object_ids))
    sellers_dict = {str(s['_id']): s for s in sellers_list}
    
    result = []
    for product in products:
        seller = sellers_dict.get(product['seller_id'])
        result.append(_product_to_response(product, seller))
    return result

@api_router.get("/products/{product_id}", response_model=ProductResponse)
async def get_product(product_id: str):
    product = await db.products.find_one({'_id': ObjectId(product_id)})
    if not product:
        raise HTTPException(status_code=404, detail='Product not found')
    seller = await db.users.find_one({'_id': ObjectId(product['seller_id'])})
    return _product_to_response(product, seller)

@api_router.get("/products/seller/my-listings", response_model=List[ProductResponse])
async def get_my_listings(current_user = Depends(get_current_user)):
    products = await db.products.find({'seller_id': str(current_user['_id'])}).sort('created_at', -1).to_list(100)
    return [_product_to_response(p, current_user) for p in products]

@api_router.get("/products/by-seller/{seller_id}", response_model=List[ProductResponse])
async def get_products_by_seller(seller_id: str, exclude: Optional[str] = None):
    query = {'seller_id': seller_id, 'status': 'active'}
    if exclude:
        try:
            query['_id'] = {'$ne': ObjectId(exclude)}
        except Exception:
            pass
    products = await db.products.find(query).sort('created_at', -1).to_list(50)
    seller = await db.users.find_one({'_id': ObjectId(seller_id)})
    return [_product_to_response(p, seller) for p in products]

@api_router.put("/products/{product_id}/status")
async def toggle_product_status(product_id: str, current_user = Depends(get_current_user)):
    product = await db.products.find_one({'_id': ObjectId(product_id)})
    if not product:
        raise HTTPException(status_code=404, detail='Product not found')
    if product['seller_id'] != str(current_user['_id']):
        raise HTTPException(status_code=403, detail='Not authorized')
    
    new_status = 'sold' if product.get('status', 'active') == 'active' else 'active'
    await db.products.update_one({'_id': ObjectId(product_id)}, {'$set': {'status': new_status}})
    
    updated_product = await db.products.find_one({'_id': ObjectId(product_id)})
    seller = await db.users.find_one({'_id': ObjectId(updated_product['seller_id'])})
    return _product_to_response(updated_product, seller)

@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, current_user = Depends(get_current_user)):
    product = await db.products.find_one({'_id': ObjectId(product_id)})
    if not product:
        raise HTTPException(status_code=404, detail='Product not found')
    if product['seller_id'] != str(current_user['_id']):
        raise HTTPException(status_code=403, detail='Not authorized')
    await db.products.delete_one({'_id': ObjectId(product_id)})
    return {'message': 'Product deleted successfully'}

@api_router.post("/upload-image")
async def upload_image(image_data: ImageUpload, current_user: dict = Depends(get_current_user)):
    try:
        upload_result = cloudinary.uploader.upload(image_data.image)
        return {"url": upload_result.get("secure_url")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to upload image: {str(e)}")

# ============= ORDER ENDPOINTS =============

SHIPPING_FEE = 5.0

@api_router.post("/orders", response_model=OrderResponse)
async def create_order(order_data: OrderCreate, current_user = Depends(get_current_user)):
    product = await db.products.find_one({'_id': ObjectId(order_data.product_id)})
    if not product:
        raise HTTPException(status_code=404, detail='Product not found')
    if product['status'] != 'active':
        raise HTTPException(status_code=400, detail='Product is not available')
    
    seller = await db.users.find_one({'_id': ObjectId(product['seller_id'])})
    order_doc = {
        '_id': ObjectId(),
        'product_id': order_data.product_id,
        'product_ids': [order_data.product_id],
        'buyer_id': str(current_user['_id']),
        'seller_id': product['seller_id'],
        'status': 'completed',
        'shipping_fee': SHIPPING_FEE,
        'items_total': product['price'],
        'grand_total': product['price'] + SHIPPING_FEE,
        'created_at': datetime.utcnow()
    }
    await db.orders.insert_one(order_doc)
    await db.products.update_one({'_id': ObjectId(order_data.product_id)}, {'$set': {'status': 'sold'}})
    
    return OrderResponse(
        id=str(order_doc['_id']),
        product_id=order_data.product_id,
        product_title=product['title'],
        product_image=product['photos'][0] if product and product.get('photos') else None,
        buyer_id=str(current_user['_id']),
        buyer_name=current_user['name'],
        buyer_phone=current_user['phone'],
        buyer_email=current_user['email'],
        seller_id=product['seller_id'],
        seller_name=seller['name'] if seller else 'Unknown',
        seller_phone=seller['phone'] if seller else '',
        status=order_doc['status'],
        created_at=order_doc['created_at']
    )

@api_router.get("/orders/seller", response_model=List[OrderResponse])
async def get_seller_orders(current_user = Depends(get_current_user)):
    orders = await db.orders.find({'seller_id': str(current_user['_id'])}).sort('created_at', -1).to_list(100)
    result = []
    for order in orders:
        product = await db.products.find_one({'_id': ObjectId(order['product_id'])})
        buyer = await db.users.find_one({'_id': ObjectId(order['buyer_id'])})
        result.append(OrderResponse(
            id=str(order['_id']),
            product_id=order['product_id'],
            product_title=product['title'] if product else 'Unknown',
            product_image=product['photos'][0] if product and product.get('photos') else None,
            buyer_id=order['buyer_id'],
            buyer_name=buyer['name'] if buyer else 'Unknown',
            buyer_phone=buyer['phone'] if buyer else '',
            buyer_email=buyer['email'] if buyer else '',
            seller_id=order['seller_id'],
            seller_name=current_user['name'],
            seller_phone=current_user['phone'],
            status=order['status'],
            created_at=order['created_at']
        ))
    return result

@api_router.get("/orders/buyer", response_model=List[OrderResponse])
async def get_buyer_orders(current_user = Depends(get_current_user)):
    orders = await db.orders.find({'buyer_id': str(current_user['_id'])}).sort('created_at', -1).to_list(100)
    result = []
    for order in orders:
        product = await db.products.find_one({'_id': ObjectId(order['product_id'])})
        seller = await db.users.find_one({'_id': ObjectId(order['seller_id'])})
        result.append(OrderResponse(
            id=str(order['_id']),
            product_id=order['product_id'],
            product_title=product['title'] if product else 'Unknown',
            product_image=product['photos'][0] if product and product.get('photos') else None,
            buyer_id=order['buyer_id'],
            buyer_name=current_user['name'],
            buyer_phone=current_user['phone'],
            buyer_email=current_user['email'],
            seller_id=order['seller_id'],
            seller_name=seller['name'] if seller else 'Unknown',
            seller_phone=seller['phone'] if seller else '',
            status=order['status'],
            created_at=order['created_at']
        ))
    return result

# ============= MESSAGE ENDPOINTS =============

@api_router.post("/messages", response_model=MessageResponse)
async def send_message(message_data: MessageCreate, current_user = Depends(get_current_user)):
    message_doc = {
        '_id': ObjectId(),
        'conversation_id': message_data.conversation_id,
        'product_id': message_data.product_id,
        'sender_id': str(current_user['_id']),
        'receiver_id': message_data.receiver_id,
        'message_text': message_data.message_text,
        'timestamp': datetime.utcnow(),
        'read_status': False
    }
    await db.messages.insert_one(message_doc)
    
    return MessageResponse(
        id=str(message_doc['_id']),
        conversation_id=message_doc['conversation_id'],
        product_id=message_doc['product_id'],
        sender_id=message_doc['sender_id'],
        sender_name=current_user['name'],
        receiver_id=message_doc['receiver_id'],
        message_text=message_doc['message_text'],
        timestamp=message_doc['timestamp'],
        read_status=message_doc['read_status']
    )

@api_router.get("/messages/{conversation_id}", response_model=List[MessageResponse])
async def get_messages(conversation_id: str, current_user = Depends(get_current_user)):
    messages = await db.messages.find({'conversation_id': conversation_id}).sort('timestamp', 1).to_list(1000)
    result = []
    for message in messages:
        sender = await db.users.find_one({'_id': ObjectId(message['sender_id'])})
        result.append(MessageResponse(
            id=str(message['_id']),
            conversation_id=message['conversation_id'],
            product_id=message['product_id'],
            sender_id=message['sender_id'],
            sender_name=sender['name'] if sender else 'Unknown',
            receiver_id=message['receiver_id'],
            message_text=message['message_text'],
            timestamp=message['timestamp'],
            read_status=message.get('read_status', False)
        ))
    return result

@api_router.get("/conversations")
async def get_conversations(current_user = Depends(get_current_user)):
    user_id = str(current_user['_id'])
    messages = await db.messages.find({
        '$or': [{'sender_id': user_id}, {'receiver_id': user_id}]
    }).sort('timestamp', -1).to_list(1000)
    
    conversations = {}
    for message in messages:
        conv_id = message['conversation_id']
        if conv_id not in conversations:
            other_user_id = message['receiver_id'] if message['sender_id'] == user_id else message['sender_id']
            other_user = await db.users.find_one({'_id': ObjectId(other_user_id)})
            product = await db.products.find_one({'_id': ObjectId(message['product_id'])})
            
            conversations[conv_id] = {
                'conversation_id': conv_id,
                'product_id': message['product_id'],
                'product_title': product['title'] if product else 'Unknown',
                'other_user_id': other_user_id,
                'other_user_name': other_user['name'] if other_user else 'Unknown',
                'last_message': message['message_text'],
                'timestamp': message['timestamp']
            }
    return list(conversations.values())

# ============= MAIN APP CONFIG =============

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()