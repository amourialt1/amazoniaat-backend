import os
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
import bcrypt
import certifi

load_dotenv(Path(__file__).parent / '.env')

mongo_url = os.environ['MONGO_URL']
db_name = os.environ['DB_NAME']
client = AsyncIOMotorClient(mongo_url, tlsCAFile=certifi.where())
db = client[db_name]

async def reset():
    email_to_reset = "ammourialt2@gmail.com"
    new_password = "123456789"
    
    hashed = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    
    result = await db.users.update_one(
        {"email": email_to_reset},
        {"$set": {"password_hash": hashed}}
    )
    
    if result.matched_count > 0:
        print("✅ تم تغيير كلمة المرور! الرقم الجديد هو: 123456789")
    else:
        print("❌ ماكو حساب بهذا الإيميل.")
    
    client.close()

asyncio.run(reset())