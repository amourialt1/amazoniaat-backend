import os
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
import certifi

load_dotenv(Path(__file__).parent / '.env')

mongo_url = os.environ['MONGO_URL']
db_name = os.environ['DB_NAME']
client = AsyncIOMotorClient(mongo_url, tlsCAFile=certifi.where())
db = client[db_name]

async def list_emails():
    users = await db.users.find({}).to_list(100)
    if not users:
        print("❌ ماكو ولا حساب بالقاعدة!")
    else:
        print("📋 الإيميلات الموجودة بالقاعدة:")
        for user in users:
            print(f"- {user.get('email', 'بدون ايميل')}")
    
    client.close()

asyncio.run(list_emails())