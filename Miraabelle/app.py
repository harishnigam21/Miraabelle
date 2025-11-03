from datetime import datetime, timedelta
from typing import Optional, List, Literal
from typing_extensions import TypedDict
import json
import uuid
import re
import os
import smtplib
import traceback
from dotenv import load_dotenv
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from fastapi import FastAPI, HTTPException, Header, Body, status, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from pydantic import BaseModel, Field, EmailStr, field_validator
from sqlalchemy import (
    create_engine, String, Integer, Boolean, DateTime, Text, Column, Float, text
)
from sqlalchemy.orm import sessionmaker, declarative_base, Mapped, mapped_column, Session
from passlib.context import CryptContext
import jwt
import uvicorn
import cloudinary
import cloudinary.uploader
import cloudinary.api
import razorpay

# =============================================================================
# INIT / CONFIG
# =============================================================================

load_dotenv()

CART_STORAGE = {}  # {user_id: [cart_item_dict, ...]}

DATABASE_URL = "mysql+pymysql://root:1234@localhost:3306/mirabelle"

ALGORITHM = "HS256"
SECRET_KEY = "miraa-belle-secret-key-2025"  # ❗change in prod
ACCESS_TOKEN_EXPIRE_MINUTES = 8 * 60  # 8 hours

# Razorpay Test Keys
RAZORPAY_KEY_ID = "rzp_test_RYZR0CLSFAS5jp"
RAZORPAY_KEY_SECRET = "jF6G2xMwg6MjMODF5cRam9kq"

pwd_ctx = CryptContext(schemes=["argon2"], deprecated="auto")
print("🔧 CryptContext initialized with argon2")

# Cloudinary Configuration
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET")
)
print("☁️ Cloudinary configured")

# Razorpay Client
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
print("💳 Razorpay client initialized")

# DB engine / session
engine = create_engine(
    DATABASE_URL,
    echo=False,
    future=True
)
print(f"📊 Database engine created: {DATABASE_URL}")

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)
Base = declarative_base()
print("📊 SessionLocal and Base initialized")


# =============================================================================
# MODELS (SQLAlchemy)
# =============================================================================

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)

class AboutPageRow(Base):
    __tablename__ = "about_pages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    brand: Mapped[str] = mapped_column(String(128), nullable=False)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

class HomePageContent(Base):
    __tablename__ = "home_pages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    hero_title: Mapped[str] = mapped_column(String(255), nullable=False)
    hero_subtitle: Mapped[str] = mapped_column(Text, nullable=True)
    hero_cta_text: Mapped[str] = mapped_column(String(64), nullable=True)
    hero_cta_link: Mapped[str] = mapped_column(String(255), nullable=True)
    featured_section_title: Mapped[str] = mapped_column(String(255), nullable=True)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

class ContactMessageDB(Base):
    __tablename__ = "contact_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    order_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False, index=True)
    items_json: Mapped[str] = mapped_column(Text, nullable=False)
    shipping_address: Mapped[str] = mapped_column(Text, nullable=True)
    payment_method: Mapped[str] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    user_name: Mapped[str] = mapped_column(String(100), nullable=False)
    user_email: Mapped[str] = mapped_column(String(100), nullable=False)
    review_text: Mapped[str] = mapped_column(Text, nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    img: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    product_title: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)

    # Razorpay IDs
    razorpay_order_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    razorpay_payment_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    razorpay_signature: Mapped[str] = mapped_column(String(500), nullable=True)

    # link to our order
    order_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    order_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)

    # Payment details
    amount: Mapped[float] = mapped_column(Float, nullable=False)  # rupees
    currency: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="created", nullable=False, index=True)
    # created / authorized / captured / refunded / failed

    payment_method: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # card, upi...

    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    contact: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    notes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    captured_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


# Create tables if not exist
Base.metadata.create_all(bind=engine)
print("📊 Database tables created/verified")


# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

class ProductFromDB(BaseModel):
    title: str
    category: str
    inventory: int
    selling_price: float
    subcategory: str
    bestseller_products: str
    mrp: float
    img: Optional[str] = None
    description: Optional[str] = None
    img2: Optional[str] = None
    img3: Optional[str] = None
    img4: Optional[str] = None

class ProductListResponse(BaseModel):
    success: bool
    count: int
    products: List[ProductFromDB]

class AboutContent(BaseModel):
    content: str

class CreateAboutRequest(BaseModel):
    slug: str = "about-us"
    brand: str = "Miraa Belle"
    content: AboutContent

class UpdateAboutRequest(BaseModel):
    brand: Optional[str] = None
    content: Optional[AboutContent] = None
    is_published: Optional[bool] = None

class AboutResponse(BaseModel):
    id: str
    slug: str
    brand: str
    is_published: bool
    created_at: str
    updated_at: str
    content: AboutContent

class CartItemRequest(BaseModel):
    product_title: str
    quantity: int = Field(default=1, ge=1)

class CartItem(BaseModel):
    product_title: str
    category: str
    selling_price: float
    mrp: float
    quantity: int
    img: str
    subtotal: float

class AddToCartResponse(BaseModel):
    success: bool
    message: str
    cart_total: float
    item_count: int

class CartResponse(BaseModel):
    success: bool
    items: List[CartItem]
    item_count: int
    cart_total: float
    discount_applied: bool
    message: str

class HomeFeature(BaseModel):
    icon: Optional[str] = None
    title: str
    description: str

class HomeProductKey(BaseModel):
    title: str
    note: Optional[str] = None

class HomeCollection(BaseModel):
    key: str
    title: str
    image: Optional[str] = None
    link: str

class HomeBanner(BaseModel):
    text: str
    cta_text: Optional[str] = None
    cta_link: Optional[str] = None

class ProductSummary(BaseModel):
    title: str
    category: str
    selling_price: float
    mrp: float
    inventory: int
    img: str
    discount_pct: float
    is_on_sale: bool

class HomeContentData(BaseModel):
    features: Optional[List[HomeFeature]] = Field(default_factory=list)
    announcement: Optional[str] = None
    current_obsessions: List[ProductSummary] = Field(default_factory=list)
    budgeted_hoops: List[ProductSummary] = Field(default_factory=list)
    collections: List[HomeCollection] = Field(default_factory=list)
    banners: List[HomeBanner] = Field(default_factory=list)
    extra: Optional[dict] = Field(default_factory=dict)

class HomePageCreate(BaseModel):
    hero_title: str = "Welcome to Miraa Belle"
    hero_subtitle: Optional[str] = "Shine with Elegance"
    hero_cta_text: Optional[str] = "Shop Now"
    hero_cta_link: Optional[str] = "/products"
    featured_section_title: Optional[str] = "Why Choose Us"
    content: HomeContentData = Field(default_factory=HomeContentData)

class HomePageUpdate(BaseModel):
    hero_title: Optional[str] = None
    hero_subtitle: Optional[str] = None
    hero_cta_text: Optional[str] = None
    hero_cta_link: Optional[str] = None
    featured_section_title: Optional[str] = None
    content: Optional[HomeContentData] = None
    is_active: Optional[bool] = None

class HomePageResponse(BaseModel):
    id: str
    hero_title: str
    hero_subtitle: Optional[str]
    hero_cta_text: Optional[str]
    hero_cta_link: Optional[str]
    featured_section_title: Optional[str]
    is_active: bool
    created_at: str
    updated_at: str
    content: HomeContentData

class LoginIn(BaseModel):
    email: str
    password_hash: str

class SignUpRequest(BaseModel):
    name: str
    email: str
    password_hash: str

class SignUpResponse(BaseModel):
    id: int
    name: str
    email: str
    is_admin: bool

class ContactMessage(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    subject: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=10, max_length=2000)

    @field_validator('name')
    def validate_name(cls, v):
        if not re.match(r'^[a-zA-Z\s]+$', v):
            raise ValueError('Name should only contain letters and spaces')
        return v.strip()

    @field_validator('subject', 'message')
    def validate_text(cls, v):
        return v.strip()

class ContactResponse(BaseModel):
    success: bool
    message: str
    timestamp: datetime

class OrderItem(BaseModel):
    product_title: str
    quantity: int
    price_per_item: float
    subtotal: float

class CreateOrderRequest(BaseModel):
    user_id: int
    items: List[OrderItem] = Field(..., min_length=1)
    shipping_address: Optional[str] = None
    payment_method: Optional[str] = "credit_card"

class UpdateOrderRequest(BaseModel):
    status: Optional[str] = Field(None, description="pending, confirmed, shipped, delivered, cancelled")
    shipping_address: Optional[str] = None
    payment_method: Optional[str] = None

class OrderResponse(BaseModel):
    id: int
    user_id: int
    order_number: str
    total_amount: float
    status: str
    payment_method: Optional[str]
    items: List[OrderItem]
    shipping_address: Optional[str]
    created_at: str
    updated_at: str

class OrderListResponse(BaseModel):
    count: int
    orders: List[OrderResponse]

class ReviewItem(BaseModel):
    id: int
    user_name: str
    user_email: str
    review_text: str
    rating: int
    product_title: str
    img: Optional[str] = None
    created_at: str

class ReviewListResponse(BaseModel):
    success: bool
    count: int
    reviews: List[ReviewItem]

class CreateReviewRequest(BaseModel):
    user_name: str = Field(..., min_length=2, max_length=100)
    user_email: EmailStr
    review_text: str = Field(..., min_length=10, max_length=2000)
    rating: int = Field(..., ge=1, le=5)
    product_title: str = Field(..., min_length=1, max_length=100)
    img: Optional[str] = Field(None, max_length=500)

    @field_validator('user_name')
    def validate_name(cls, v):
        if not re.match(r'^[a-zA-Z\s]+$', v):
            raise ValueError("Name should only contain letters and spaces")
        return v.strip()

    @field_validator('review_text')
    def validate_review(cls, v):
        return v.strip()

class CreateReviewResponse(BaseModel):
    success: bool
    message: str
    review: ReviewItem

# Razorpay: order create
class RazorpayOrderRequest(BaseModel):
    amount: float = Field(..., gt=0, description="Amount in INR")
    currency: str = Field(default="INR")
    receipt: Optional[str] = None
    notes: Optional[dict] = Field(default_factory=dict)

class RazorpayOrderResponse(BaseModel):
    id: str
    entity: str
    amount: int
    amount_paid: int
    amount_due: int
    currency: str
    receipt: Optional[str]
    status: str
    created_at: int

# Razorpay: verify
class PaymentVerificationRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str

class PaymentVerificationResponse(BaseModel):
    success: bool
    message: str
    order_id: Optional[str] = None
    payment_id: Optional[str] = None

# Payments read
class PaymentResponse(BaseModel):
    id: int
    razorpay_order_id: str
    razorpay_payment_id: str
    order_number: Optional[str]
    user_id: Optional[int]
    amount: float
    currency: str
    status: str
    payment_method: Optional[str]
    created_at: str
    captured_at: Optional[str]

class PaymentListResponse(BaseModel):
    success: bool
    count: int
    payments: List[PaymentResponse]


# ---- NEW CHECKOUT SCHEMAS ----
class CheckoutCartItem(BaseModel):
    product_title: str
    quantity: int
    price_per_item: float
    img: Optional[str] = None

class CheckoutStartRequest(BaseModel):
    user_id: int = Field(..., description="logged in user id or 0 for guest")
    shipping_address: str
    contact_phone: str
    contact_email: Optional[str] = None
    items: List[CheckoutCartItem]

class CheckoutStartResponse(BaseModel):
    order_id: int
    order_number: str
    amount_rupees: float
    razorpay_order: RazorpayOrderResponse


print("✅ All Pydantic schemas defined")


# =============================================================================
# HELPERS (auth, transform, etc.)
# =============================================================================

def hash_pw(pw: str) -> str:
    hashed = pwd_ctx.hash(pw)
    print("🔐 Password hashed successfully")
    return hashed

def verify_pw(pw: str, hashed: str) -> bool:
    result = pwd_ctx.verify(pw, hashed)
    print(f"🔐 Password verification: {result}")
    return result

def create_access_token(sub: str, role: str) -> str:
    exp = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": sub, "role": role, "exp": exp}
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    print(f"🎫 Token created for user: {sub} with role: {role}")
    return token

def get_db() -> Session:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def row_to_resp(row: AboutPageRow) -> AboutResponse:
    content_data = json.loads(row.content_json)
    return AboutResponse(
        id=row.id,
        slug=row.slug,
        brand=row.brand,
        is_published=row.is_published,
        created_at=row.created_at.isoformat() + "Z",
        updated_at=row.updated_at.isoformat() + "Z",
        content=AboutContent(**content_data)
    )

def home_row_to_response(row: HomePageContent) -> HomePageResponse:
    content_data = json.loads(row.content_json)
    return HomePageResponse(
        id=row.id,
        hero_title=row.hero_title,
        hero_subtitle=row.hero_subtitle,
        hero_cta_text=row.hero_cta_text,
        hero_cta_link=row.hero_cta_link,
        featured_section_title=row.featured_section_title,
        is_active=row.is_active,
        created_at=row.created_at.isoformat() + "Z",
        updated_at=row.updated_at.isoformat() + "Z",
        content=HomeContentData(**content_data)
    )

def reviewrowtoitem(row: Review) -> ReviewItem:
    return ReviewItem(
        id=row.id,
        user_name=row.user_name,
        user_email=row.user_email,
        review_text=row.review_text,
        rating=row.rating,
        product_title=row.product_title,
        img=row.img or "",
        created_at=row.created_at.isoformat() + "Z"
    )


# =============================================================================
# DEFAULT SEEDED CONTENT
# =============================================================================

DEFAULT_MIRAA_BELLE = AboutContent(
    content=(
        "Shine with Elegance.\n\n"
        "At Miraa Belle, we believe jewelry should be more than an accessory – it should be a daily reminder of your quiet power and timeless elegance.\n\n"
        "Our journey began when a mother, balancing dreams and motherhood, envisioned jewelry that reflects a woman's grace while standing up to the pace of her day. Each piece is thoughtfully designed and crafted with anti-tarnish gold plating, ensuring your favorites remain your favorites for years, not months.\n\n"
        "We source high-quality materials and work with skilled artisans to bring you collections that whisper luxury yet feel personal, wearable, and versatile. From layered necklaces that complement your coffee runs to statement pieces that sparkle under soft dinner lights, Miraa Belle is here to celebrate you.\n\n"
        "And as a mother building a brand with her daughter by her side, every piece carries a promise:\n\n"
        "✨ To add a little sparkle from our world to yours.\n"
        "✨ To remind you that elegance isn't loud; it's lasting.\n\n"
        "Thank you for choosing to shine with us."
    )
)

DEFAULT_HOME_CONTENT = HomeContentData(
    features=[
        HomeFeature(
            icon="✨",
            title="Anti-Tarnish Quality",
            description="Our jewelry is crafted with anti-tarnish gold plating that keeps your pieces shining for years."
        ),
        HomeFeature(
            icon="💎",
            title="Everyday Elegance",
            description="Designed for the modern woman who values both style and practicality in her daily life."
        ),
        HomeFeature(
            icon="🎁",
            title="Perfect Gifts",
            description="Each piece comes beautifully packaged, making it the perfect gift for yourself or loved ones."
        )
    ],
    announcement="New Collection Coming Soon! Sign up for exclusive early access.",
    current_obsessions=[],
    budgeted_hoops=[],
    collections=[
        HomeCollection(
            key="bracelets",
            title="Bracelets",
            image="",
            link="/products/category/Bracelets"
        ),
        HomeCollection(
            key="earrings",
            title="Earrings",
            image="",
            link="/products/category/Earrings"
        ),
        HomeCollection(
            key="necklaces",
            title="Necklaces",
            image="",
            link="/products/category/Necklaces"
        )
    ],
    banners=[
        HomeBanner(
            text="Discover timeless elegance with our anti-tarnish jewelry collection.",
            cta_text="Shop Now",
            cta_link="/products"
        )
    ],
    extra={}
)

print("📝 Default content initialized")


# =============================================================================
# LOGIN GRAPH (mini pipeline style)
# =============================================================================

class LoginState(TypedDict, total=False):
    email: str
    password_hash: str
    valid_input: bool
    ok: bool
    role: str
    user_id: int
    token: str
    message: str

def node_validate(state: LoginState) -> LoginState:
    email = state.get("email") or ""
    pw = state.get("password_hash") or ""
    if email and pw:
        return {"valid_input": True}
    return {"valid_input": False, "ok": False, "message": "Email and password required"}

def node_auth(state: LoginState) -> LoginState:
    email = state.get("email", "")
    pw = state.get("password_hash", "")
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if user and verify_pw(pw, user.password_hash):
            role = "admin" if user.is_admin else "user"
            return {"ok": True, "role": role, "user_id": user.id, "message": "Authenticated"}
        return {"ok": False, "role": "user", "message": "Invalid credentials"}
    finally:
        db.close()

def node_issue_token(state: LoginState) -> LoginState:
    email = state.get("email", "")
    role = state.get("role", "user")
    token = create_access_token(sub=email, role=role)
    return {"token": token}

def run_login_graph(email: str, password_hash: str) -> LoginState:
    state: LoginState = {"email": email, "password_hash": password_hash}
    state.update(node_validate(state))
    if not state.get("valid_input"):
        return state
    state.update(node_auth(state))
    if not state.get("ok"):
        return state
    state.update(node_issue_token(state))
    return state


# =============================================================================
# FASTAPI APP SETUP
# =============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    on_startup()
    yield

app = FastAPI(title="Miraa Belle API", version="1.0.0", lifespan=lifespan)
print("🚀 FastAPI app initialized")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
print("🔓 CORS middleware enabled")


# =============================================================================
# STARTUP SEED LOGIC
# =============================================================================
def on_startup():
    print("\n🌟 Starting up Miraa Belle API...")
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # seed users
        if not db.query(User).first():
            db.add(User(name="Admin User", email="admin@example.com", password_hash=hash_pw("admin123"), is_admin=True))
            db.add(User(name="Regular User", email="user@example.com", password_hash=hash_pw("user123"), is_admin=False))
            db.commit()
            print("✅ Default users created")
        else:
            print("👤 Users already exist in database")

        # seed about page
        if not db.query(AboutPageRow).filter(AboutPageRow.slug == "about-us").first():
            now = datetime.utcnow()
            db.add(AboutPageRow(
                id=str(uuid.uuid4()),
                slug="about-us",
                brand="Miraa Belle",
                content_json=DEFAULT_MIRAA_BELLE.model_dump_json(),
                is_published=True,
                created_at=now,
                updated_at=now
            ))
            db.commit()
            print("✅ Default About Us page created")
        else:
            print("📄 About Us page already exists")

        # seed home page
        if not db.query(HomePageContent).filter(HomePageContent.is_active == True).first():
            now = datetime.utcnow()
            db.add(HomePageContent(
                id=str(uuid.uuid4()),
                hero_title="Welcome to Miraa Belle",
                hero_subtitle="Shine with Elegance",
                hero_cta_text="Shop Now",
                hero_cta_link="/products",
                featured_section_title="Why Choose Us",
                content_json=DEFAULT_HOME_CONTENT.model_dump_json(),
                is_active=True,
                created_at=now,
                updated_at=now
            ))
            db.commit()
            print("✅ Default Home page created")
        else:
            print("🏠 Home page already exists")

    finally:
        db.close()
    print("🌟 Startup completed!\n")


# =============================================================================
# AUTH ROUTES
# =============================================================================
@app.post("/login")
def login(body: LoginIn):
    out = run_login_graph(body.email, body.password_hash)
    if not out.get("ok"):
        raise HTTPException(status_code=401, detail=out.get("message", "Unauthorized"))
    return {
        "ok": True,
        "role": out.get("role", "user"),
        "token": out.get("token", ""),
        "message": out.get("message", "Authenticated"),
    }

@app.post("/signup", response_model=SignUpResponse)
def signup(body: SignUpRequest):
    if not body.name or not body.email or not body.password_hash:
        raise HTTPException(status_code=400, detail="Name, email, and password required")

    if len(body.password_hash) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

    if len(body.name.strip()) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters")

    db = SessionLocal()
    try:
        existing_user = db.query(User).filter(User.email == body.email).first()
        if existing_user:
            raise HTTPException(status_code=409, detail="Email already registered")

        new_user = User(
            name=body.name.strip(),
            email=body.email.lower().strip(),
            password_hash=hash_pw(body.password_hash),
            is_admin=False
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        return SignUpResponse(
            id=new_user.id,
            name=new_user.name,
            email=new_user.email,
            is_admin=new_user.is_admin
        )

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail="Error creating user")
    finally:
        db.close()


# =============================================================================
# PRODUCTS ROUTES
# =============================================================================
@app.get("/products", response_model=ProductListResponse)
def get_all_products():
    sql = text("""
        SELECT 
            `title`,
            `category`,
            `selling_price`,
            `mrp`,
            `inventory`,
            `img`,
            `img2`,
            `img3`,
            `img4`,
            `description`,
            `subcategory`,
            `bestseller_products`
        FROM `products`
        ORDER BY `title`;
    """)
    try:
        with engine.connect() as conn:
            result = conn.execute(sql)
            rows = []
            for r in result:
                rows.append({
                    "title": r.title or "",
                    "category": r.category or "",
                    "selling_price": float(r.selling_price) if r.selling_price else 0.0,
                    "mrp": float(r.mrp) if r.mrp else 0.0,
                    "inventory": int(r.inventory) if r.inventory else 0,
                    "img": r.img if r.img else "",
                    "img2": r.img2 if r.img2 else "",
                    "img3": r.img3 if r.img3 else "",
                    "img4": r.img4 if r.img4 else "",
                    "description": r.description if r.description else "",
                    "subcategory": r.subcategory or "General",
                    "bestseller_products": r.bestseller_products or "No"
                })

        if not rows:
            raise HTTPException(status_code=404, detail="No products found")

        return ProductListResponse(
            success=True,
            count=len(rows),
            products=rows
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching products: {str(e)}")


@app.get("/products/search/{title}")
def get_product_by_title(title: str):
    """Get a specific product by title (exact match or partial)"""
    print(f"📲 /products/search/{title} GET endpoint called")

    sql = text("""
        SELECT
            `title`,
            `category`,
            `selling_price`,
            `mrp`,
            `inventory`,
            COALESCE(`subcategory`, 'General') as `subcategory`,
            COALESCE(`bestseller_products`, 'No') as `bestseller_products`,
            `img`
        FROM `products`
        WHERE `title` LIKE :title
        ORDER BY `title`
        LIMIT 10;
    """)

    try:
        with engine.connect() as conn:
            result = conn.execute(sql, {"title": f"%{title}%"})
            rows = []
            for r in result:
                rows.append({
                    "title": r.title or "",
                    "category": r.category or "",
                    "selling_price": float(r.selling_price) if r.selling_price else 0.0,
                    "mrp": float(r.mrp) if r.mrp else 0.0,
                    "inventory": int(r.inventory) if r.inventory else 0,
                    "subcategory": r.subcategory or "General",
                    "bestseller_products": r.bestseller_products or "No",
                    "img": r.img if r.img else ""
                })

            if not rows:
                print(f"❌ No products found matching: {title}")
                raise HTTPException(status_code=404, detail="No products found")

            print(f"✅ Found {len(rows)} products matching: {title}")
            return {
                "success": True,
                "count": len(rows),
                "products": rows
            }

    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error searching products: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")

@app.get("/products 1000", response_model=ProductListResponse)
def get_all_products_under_1000():
    sql = text("""
        SELECT 
            `title`,
            `category`,
            `selling_price`,
            `mrp`,
            `inventory`,
            `img`,
            `img2`,
            `img3`,
            `img4`,
            `description`,
            `subcategory`,
            `bestseller_products`
        FROM `products`
        WHERE `mrp` < 1000
        ORDER BY `title`;
    """)
    try:
        with engine.connect() as conn:
            result = conn.execute(sql)
            rows = []
            for r in result:
                rows.append({
                    "title": r.title or "",
                    "category": r.category or "",
                    "selling_price": float(r.selling_price) if r.selling_price else 0.0,
                    "mrp": float(r.mrp) if r.mrp else 0.0,
                    "inventory": int(r.inventory) if r.inventory else 0,
                    "img": r.img if r.img else "",
                    "img2": r.img2 if r.img2 else "",
                    "img3": r.img3 if r.img3 else "",
                    "img4": r.img4 if r.img4 else "",
                    "description": r.description if r.description else "",
                    "subcategory": r.subcategory or "General",
                    "bestseller_products": r.bestseller_products or "No"
                })

        if not rows:
            raise HTTPException(status_code=404, detail="No products found")

        return ProductListResponse(
            success=True,
            count=len(rows),
            products=rows
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching products: {str(e)}")


@app.get("/products 1000-2200", response_model=ProductListResponse)
def get_all_products_mid_range():
    sql = text("""
        SELECT 
            `title`,
            `category`,
            `selling_price`,
            `mrp`,
            `inventory`,
            `img`,
            `img2`,
            `img3`,
            `img4`,
            `description`,
            `subcategory`,
            `bestseller_products`
        FROM `products`
        WHERE `mrp` > 1000 AND `mrp` < 2200
        ORDER BY `title`;
    """)
    try:
        with engine.connect() as conn:
            result = conn.execute(sql)
            rows = []
            for r in result:
                rows.append({
                    "title": r.title or "",
                    "category": r.category or "",
                    "selling_price": float(r.selling_price) if r.selling_price else 0.0,
                    "mrp": float(r.mrp) if r.mrp else 0.0,
                    "inventory": int(r.inventory) if r.inventory else 0,
                    "img": r.img if r.img else "",
                    "img2": r.img2 if r.img2 else "",
                    "img3": r.img3 if r.img3 else "",
                    "img4": r.img4 if r.img4 else "",
                    "description": r.description if r.description else "",
                    "subcategory": r.subcategory or "General",
                    "bestseller_products": r.bestseller_products or "No"
                })

        if not rows:
            raise HTTPException(status_code=404, detail="No products found")

        return ProductListResponse(
            success=True,
            count=len(rows),
            products=rows
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching products: {str(e)}")


@app.get("/products/category/{category}")
def get_products_by_category(category: str):
    sql = text("""
        SELECT
            `title`,
            `category`,
            `selling_price`,
            `mrp`,
            `inventory`,
            COALESCE(`subcategory`, 'General') as `subcategory`,
            COALESCE(`bestseller_products`, 'No') as `bestseller_products`,
            `img`
        FROM `products`
        WHERE `category` LIKE :category
        ORDER BY `title`;
    """)
    try:
        with engine.connect() as conn:
            result = conn.execute(sql, {"category": f"%{category}%"})
            rows = []
            for r in result:
                rows.append({
                    "title": r.title or "",
                    "category": r.category or "",
                    "selling_price": float(r.selling_price) if r.selling_price else 0.0,
                    "mrp": float(r.mrp) if r.mrp else 0.0,
                    "inventory": int(r.inventory) if r.inventory else 0,
                    "subcategory": r.subcategory or "General",
                    "bestseller_products": r.bestseller_products or "No",
                    "img": r.img if r.img else ""
                })

        return {
            "success": True,
            "category": category,
            "count": len(rows),
            "products": rows
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")


@app.get("/products/subcategories")
def list_subcategories():
    sql = text("""
        SELECT DISTINCT COALESCE(NULLIF(TRIM(subcategory), ''), 'General') AS subcategory
        FROM products
        ORDER BY subcategory
    """)
    with engine.connect() as conn:
        result = conn.execute(sql)
        subs = [r.subcategory for r in result]
    return {"success": True, "count": len(subs), "subcategories": subs}


@app.get("/products/{category}/subcategories")
def list_subcategories_by_category(category: str):
    sql = text("""
        SELECT DISTINCT COALESCE(NULLIF(TRIM(subcategory), ''), 'General') AS subcategory
        FROM products
        WHERE LOWER(category) = LOWER(:category)
        ORDER BY subcategory
    """)
    with engine.connect() as conn:
        result = conn.execute(sql, {"category": category})
        subs = [r.subcategory for r in result]
    return {"success": True, "category": category, "count": len(subs), "subcategories": subs}


@app.get("/products/subcategory/{subcategory}")
def get_products_by_subcategory(subcategory: str):
    sql = text("""
        SELECT
            `title`,
            `category`,
            `selling_price`,
            `mrp`,
            `inventory`,
            COALESCE(`subcategory`, 'General') AS `subcategory`,
            COALESCE(`bestseller_products`, 'No') AS `bestseller_products`,
            `img`
        FROM `products`
        WHERE LOWER(COALESCE(`subcategory`, '')) = LOWER(:subcategory)
        ORDER BY `title`;
    """)
    with engine.connect() as conn:
        result = conn.execute(sql, {"subcategory": subcategory})
        rows = []
        for r in result:
            rows.append({
                "title": r.title or "",
                "category": r.category or "",
                "selling_price": float(r.selling_price or 0.0),
                "mrp": float(r.mrp or 0.0),
                "inventory": int(r.inventory or 0),
                "subcategory": r.subcategory or "General",
                "bestseller_products": r.bestseller_products or "No",
                "img": r.img or ""
            })
    return {"success": True, "subcategory": subcategory, "count": len(rows), "products": rows}


def fetch_products_by_category(category: str, limit: int = 12) -> List[dict]:
    sql = text("""
        SELECT title, category, selling_price, mrp, inventory, img
        FROM products
        WHERE LOWER(category) = LOWER(:category)
        ORDER BY title
        LIMIT :limit
    """)
    with engine.connect() as conn:
        result = conn.execute(sql, {"category": category, "limit": limit})
        rows = []
        for r in result:
            sp = float(r.selling_price or 0.0)
            mrp = float(r.mrp or 0.0)
            discount_pct = round(100 * (mrp - sp) / mrp, 1) if mrp > 0 else 0.0
            rows.append({
                "title": r.title or "",
                "category": r.category or "",
                "selling_price": sp,
                "mrp": mrp,
                "inventory": int(r.inventory or 0),
                "img": r.img or "",
                "discount_pct": discount_pct,
                "is_on_sale": mrp > sp
            })
        return rows

def fetch_bestsellers(limit: int = 8) -> List[dict]:
    sql = text("""
        SELECT title, category, selling_price, mrp, inventory, img
        FROM products
        WHERE LOWER(COALESCE(NULLIF(TRIM(bestseller_products), ''), 'no')) IN ('yes','bestseller','true','1')
        ORDER BY title
        LIMIT :limit
    """)
    with engine.connect() as conn:
        result = conn.execute(sql, {"limit": limit})
        rows = []
        for r in result:
            sp = float(r.selling_price or 0.0)
            mrp = float(r.mrp or 0.0)
            discount_pct = round(100 * (mrp - sp) / mrp, 1) if mrp > 0 else 0.0
            rows.append({
                "title": r.title or "",
                "category": r.category or "",
                "selling_price": sp,
                "mrp": mrp,
                "inventory": int(r.inventory or 0),
                "img": r.img or "",
                "discount_pct": discount_pct,
                "is_on_sale": mrp > sp
            })
        return rows


# =============================================================================
# CONTACT ROUTE
# =============================================================================
@app.post("/api/contact", response_model=ContactResponse)
def submit_contact_form(message: ContactMessage):
    db = SessionLocal()
    try:
        new_message = ContactMessageDB(
            name=message.name,
            email=message.email,
            subject=message.subject,
            message=message.message,
            created_at=datetime.utcnow()
        )
        db.add(new_message)
        db.commit()
        db.refresh(new_message)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail="Error saving message")
    finally:
        db.close()

    send_contact_email(message)

    return ContactResponse(
        success=True,
        message="Thank you for your message! We'll get back to you soon.",
        timestamp=datetime.utcnow()
    )

def send_contact_email(message: ContactMessage):
    try:
        smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_username = os.getenv("SMTP_USERNAME")
        smtp_password = os.getenv("SMTP_PASSWORD")
        recipient_email = os.getenv("CONTACT_RECIPIENT_EMAIL", "contact@miraabelle.com")

        if not smtp_username or not smtp_password:
            print("❌ SMTP credentials not configured")
            return

        msg = MIMEMultipart()
        msg['From'] = smtp_username
        msg['To'] = recipient_email
        msg['Subject'] = f"Contact Form: {message.subject}"

        body = f"""
New contact form submission:

Name: {message.name}
Email: {message.email}
Subject: {message.subject}

Message:
{message.message}

---
Sent from Miraa Belle website contact form
"""
        msg.attach(MIMEText(body, 'plain'))

        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(smtp_username, smtp_password)
        text_msg = msg.as_string()
        server.sendmail(smtp_username, recipient_email, text_msg)
        server.quit()

        print(f"✅ Contact email sent successfully to {recipient_email}")
    except Exception as e:
        print(f"❌ Failed to send contact email: {str(e)}")


# =============================================================================
# ORDER ROUTES
# =============================================================================

@app.post("/orders", response_model=OrderResponse)
def create_order(order_data: CreateOrderRequest):
    """
    This is a generic/manual create.
    NOTE: Checkout flow should use /checkout/start instead.
    """
    db = SessionLocal()
    try:
        # enrich items with subtotal
        order_data.items = [
            item.model_copy(update={"subtotal": item.quantity * item.price_per_item})
            for item in order_data.items
        ]
        total_amount = sum(item.subtotal for item in order_data.items)

        order_number = f"ORD-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"

        new_order = Order(
            user_id=order_data.user_id,
            order_number=order_number,
            total_amount=total_amount,
            status="pending",
            items_json=json.dumps([item.model_dump() for item in order_data.items]),
            shipping_address=order_data.shipping_address,
            payment_method=order_data.payment_method,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )

        db.add(new_order)
        db.commit()
        db.refresh(new_order)

        return OrderResponse(
            id=new_order.id,
            user_id=new_order.user_id,
            order_number=new_order.order_number,
            total_amount=new_order.total_amount,
            status=new_order.status,
            payment_method=new_order.payment_method,
            items=order_data.items,
            shipping_address=new_order.shipping_address,
            created_at=new_order.created_at.isoformat() + "Z",
            updated_at=new_order.updated_at.isoformat() + "Z",
        )

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error creating order: {str(e)}")
    finally:
        db.close()


@app.get("/orders/{order_id}", response_model=OrderResponse)
def get_order(order_id: int):
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")

        items = json.loads(order.items_json)

        return OrderResponse(
            id=order.id,
            user_id=order.user_id,
            order_number=order.order_number,
            total_amount=order.total_amount,
            status=order.status,
            payment_method=order.payment_method,
            items=items,
            shipping_address=order.shipping_address,
            created_at=order.created_at.isoformat() + "Z",
            updated_at=order.updated_at.isoformat() + "Z",
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")
    finally:
        db.close()


@app.get("/orders/user/{user_id}", response_model=OrderListResponse)
def get_user_orders(user_id: int):
    db = SessionLocal()
    try:
        orders = (
            db.query(Order)
            .filter(Order.user_id == user_id)
            .order_by(Order.created_at.desc())
            .all()
        )

        order_responses = []
        for order in orders:
            items = json.loads(order.items_json)
            order_responses.append(OrderResponse(
                id=order.id,
                user_id=order.user_id,
                order_number=order.order_number,
                total_amount=order.total_amount,
                status=order.status,
                payment_method=order.payment_method,
                items=items,
                shipping_address=order.shipping_address,
                created_at=order.created_at.isoformat() + "Z",
                updated_at=order.updated_at.isoformat() + "Z",
            ))

        return OrderListResponse(
            count=len(order_responses),
            orders=order_responses
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")
    finally:
        db.close()


@app.patch("/orders/{order_id}", response_model=OrderResponse)
def update_order(order_id: int, update_data: UpdateOrderRequest):
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")

        if update_data.status:
            order.status = update_data.status
        if update_data.shipping_address:
            order.shipping_address = update_data.shipping_address
        if update_data.payment_method:
            order.payment_method = update_data.payment_method

        order.updated_at = datetime.utcnow()

        db.commit()
        db.refresh(order)

        items = json.loads(order.items_json)

        return OrderResponse(
            id=order.id,
            user_id=order.user_id,
            order_number=order.order_number,
            total_amount=order.total_amount,
            status=order.status,
            payment_method=order.payment_method,
            items=items,
            shipping_address=order.shipping_address,
            created_at=order.created_at.isoformat() + "Z",
            updated_at=order.updated_at.isoformat() + "Z",
        )

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")
    finally:
        db.close()


# =============================================================================
# ABOUT / HOME ROUTES
# =============================================================================
@app.get("/about", response_model=AboutResponse)
def get_about_us():
    db = SessionLocal()
    try:
        about = db.query(AboutPageRow).filter(
            AboutPageRow.slug == "about-us",
            AboutPageRow.is_published == True
        ).first()

        if not about:
            raise HTTPException(status_code=404, detail="About Us page not found")

        return row_to_resp(about)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")
    finally:
        db.close()


@app.get("/home", response_model=HomePageResponse)
def get_home_page():
    db = SessionLocal()
    try:
        home = db.query(HomePageContent).filter(HomePageContent.is_active == True).first()
        if not home:
            raise HTTPException(status_code=404, detail="Home page not found")

        content_dict = json.loads(home.content_json)

        content_data = HomeContentData(
            features=[HomeFeature(**f) for f in content_dict.get('features', [])],
            announcement=content_dict.get('announcement'),
            current_obsessions=[ProductSummary(**p) for p in fetch_bestsellers()],
            budgeted_hoops=[ProductSummary(**p) for p in fetch_products_by_category("Hoops")],
            collections=[HomeCollection(**c) for c in content_dict.get('collections', [])],
            banners=[HomeBanner(**b) for b in content_dict.get('banners', [])],
            extra=content_dict.get('extra', {}),
        )

        return {
            "id": home.id,
            "hero_title": home.hero_title,
            "hero_subtitle": home.hero_subtitle,
            "hero_cta_text": home.hero_cta_text,
            "hero_cta_link": home.hero_cta_link,
            "featured_section_title": home.featured_section_title,
            "is_active": home.is_active,
            "created_at": home.created_at.isoformat() + "Z",
            "updated_at": home.updated_at.isoformat() + "Z",
            "content": content_data.model_dump()
        }
    finally:
        db.close()


# =============================================================================
# REVIEWS ROUTES
# =============================================================================
@app.get("/reviews", response_model=ReviewListResponse)
def get_all_reviews():
    db = SessionLocal()
    try:
        rows = db.query(Review).order_by(Review.created_at.desc()).all()

        if not rows:
            return ReviewListResponse(success=True, count=0, reviews=[])

        mapped = [reviewrowtoitem(r) for r in rows]

        return ReviewListResponse(
            success=True,
            count=len(mapped),
            reviews=mapped
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching reviews: {str(e)}")
    finally:
        db.close()


@app.post("/reviews", response_model=CreateReviewResponse)
def create_review(review: CreateReviewRequest):
    db = SessionLocal()
    try:
        new_review = Review(
            user_name=review.user_name,
            user_email=review.user_email,
            review_text=review.review_text,
            rating=review.rating,
            product_title=review.product_title,
            img=review.img,
            created_at=datetime.utcnow()
        )

        db.add(new_review)
        db.commit()
        db.refresh(new_review)

        review_item = reviewrowtoitem(new_review)

        return CreateReviewResponse(
            success=True,
            message="Review submitted successfully",
            review=review_item
        )

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error creating review: {str(e)}")
    finally:
        db.close()


# =============================================================================
# HEALTH
# =============================================================================
@app.get("/health")
def health_check():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Service unavailable: {str(e)}")


# =============================================================================
# CHECKOUT FLOW (NEW)
# =============================================================================
@app.post("/checkout/start", response_model=CheckoutStartResponse)
def start_checkout(body: CheckoutStartRequest):
    """
    Step 1 of checkout.
    - Create local order row (status='pending')
    - Create Razorpay order with total = subtotal + tax + shipping
    - Return razorpay order info to frontend
    """
    
    # 1. Calculate item subtotals
    enriched_items = []
    subtotal = 0.0
    
    for it in body.items:
        item_subtotal = it.quantity * it.price_per_item
        subtotal += item_subtotal
        enriched_items.append({
            "product_title": it.product_title,
            "quantity": it.quantity,
            "price_per_item": it.price_per_item,
            "subtotal": item_subtotal,
            "img": it.img,
        })
    
    # 2. Add tax (3%) and shipping (₹60 if subtotal ≤ ₹699, else free)
    tax_rate = 0.03
    shipping_threshold = 699.0
    shipping_flat = 60.0
    
    tax_amount = round(subtotal * tax_rate, 2)
    shipping_amount = 0.0 if subtotal > shipping_threshold else shipping_flat
    
    total_amount = round(subtotal + tax_amount + shipping_amount, 2)
    
    # 3. Generate order number
    order_number = f"ORD-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
    
    db = SessionLocal()
    try:
        # 4. Insert local order row (status='pending')
        new_order = Order(
            user_id=body.user_id,
            order_number=order_number,
            total_amount=total_amount,  # Now includes tax + shipping
            status="pending",
            items_json=json.dumps(enriched_items),
            shipping_address=body.shipping_address,
            payment_method="creditcard",  # placeholder
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(new_order)
        db.commit()
        db.refresh(new_order)
        
        # 5. Create Razorpay order with correct total
        amount_in_paise = int(total_amount * 100)
        rz_notes = {
            "order_id": str(new_order.id),
            "order_number": new_order.order_number,
            "user_id": str(body.user_id),
            "shipping_address": body.shipping_address,
            "contact_phone": body.contact_phone,
            "contact_email": body.contact_email or "",
        }
        
        rz_order = razorpay_client.order.create(data={
            "amount": amount_in_paise,
            "currency": "INR",
            "receipt": new_order.order_number,
            "notes": rz_notes,
        })
        
        # 6. Return to frontend
        return CheckoutStartResponse(
            order_id=new_order.id,
            order_number=new_order.order_number,
            amount_rupees=total_amount,
            razorpay_order=RazorpayOrderResponse(**rz_order)
        )
        
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Checkout start failed: {str(e)}")
    finally:
        db.close()



# =============================================================================
# (LEGACY) CREATE RAZORPAY ORDER DIRECTLY
# =============================================================================
@app.post("/payment/create-order", response_model=RazorpayOrderResponse)
def create_razorpay_order(order_request: RazorpayOrderRequest):
    """
    LEGACY.
    New flow should use /checkout/start.
    """
    print(f"📲 /payment/create-order -> ₹{order_request.amount}")

    try:
        amount_in_paise = int(order_request.amount * 100)

        if not order_request.receipt:
            order_request.receipt = f"receipt_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"

        order_data = {
            "amount": amount_in_paise,
            "currency": order_request.currency,
            "receipt": order_request.receipt,
            "notes": order_request.notes,
        }

        razorpay_order = razorpay_client.order.create(data=order_data)

        print(f"✅ Razorpay order created {razorpay_order['id']}")
        return RazorpayOrderResponse(**razorpay_order)

    except razorpay.errors.BadRequestError as e:
        raise HTTPException(status_code=400, detail=f"Bad request: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating order: {str(e)}")


# =============================================================================
# VERIFY PAYMENT + SAVE PAYMENT + UPDATE ORDER
# =============================================================================
@app.post("/payment/verify", response_model=PaymentVerificationResponse)
def verify_payment(verification: PaymentVerificationRequest):
    """
    Frontend sends {razorpay_order_id, razorpay_payment_id, razorpay_signature}
    We:
      1. verify signature
      2. fetch payment + order from Razorpay
      3. insert into payments with {order_id, order_number, user_id}
      4. mark that order.status = 'confirmed' if success
    """

    print("📲 /payment/verify called")
    print(f"🔍 order_id   = {verification.razorpay_order_id}")
    print(f"🔍 payment_id = {verification.razorpay_payment_id}")
    print(f"🔍 signature  = {verification.razorpay_signature[:20]}...")

    # block swagger dummy junk
    if (
        verification.razorpay_order_id == "string" or
        verification.razorpay_payment_id == "string" or
        verification.razorpay_signature == "string"
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid payment data. Please complete an actual payment."
        )

    db: Session = SessionLocal()

    try:
        # 1️⃣ verify signature
        params_dict = {
            "razorpay_order_id": verification.razorpay_order_id,
            "razorpay_payment_id": verification.razorpay_payment_id,
            "razorpay_signature": verification.razorpay_signature,
        }

        try:
            razorpay_client.utility.verify_payment_signature(params_dict)
            signature_ok = True
            print("✅ Signature OK")
        except razorpay.errors.SignatureVerificationError as e:
            print(f"❌ Signature mismatch: {str(e)}")
            signature_ok = False

        if not signature_ok:
            return PaymentVerificationResponse(
                success=False,
                message="Signature mismatch. Payment not trusted.",
                order_id=verification.razorpay_order_id,
                payment_id=verification.razorpay_payment_id,
            )

        # 2️⃣ fetch Razorpay payment details
        try:
            payment_details = razorpay_client.payment.fetch(
                verification.razorpay_payment_id
            )
            print(
                f"💳 Razorpay status={payment_details.get('status')} "
                f"amount={payment_details.get('amount')}"
            )
        except Exception as fetch_err:
            print(f"⚠️ Could not fetch payment details: {fetch_err}")
            payment_details = {
                "amount": 0,
                "currency": "INR",
                "status": "authorized",
                "method": "unknown",
                "email": None,
                "contact": None,
                "notes": {},
                "created_at": int(datetime.utcnow().timestamp()),
            }

        # 3️⃣ fetch Razorpay order (to recover our notes)
        try:
            razorpay_order_obj = razorpay_client.order.fetch(
                verification.razorpay_order_id
            )
        except Exception as e:
            print(f"⚠️ Could not fetch razorpay order: {e}")
            razorpay_order_obj = {"notes": {}}

        notes_obj = razorpay_order_obj.get("notes", {}) or {}

        internal_order_id = notes_obj.get("order_id")
        internal_order_number = notes_obj.get("order_number")
        internal_user_id = notes_obj.get("user_id")

        # load our local order row
        order_row = None
        if internal_order_id is not None:
            try:
                order_row = db.query(Order).filter(
                    Order.id == int(internal_order_id)
                ).first()
            except:
                order_row = None

        # 4️⃣ check if payment already saved
        existing_payment = (
            db.query(Payment)
            .filter(Payment.razorpay_payment_id == verification.razorpay_payment_id)
            .first()
        )
        if existing_payment:
            print("ℹ️ payment already saved in DB")
            # still mark confirmed if needed
            if order_row:
                if payment_details.get("status") in ["captured", "authorized"]:
                    order_row.status = "confirmed"
                    order_row.payment_method = payment_details.get("method", order_row.payment_method)
                    order_row.updated_at = datetime.utcnow()
                    db.commit()

            return PaymentVerificationResponse(
                success=True,
                message="Payment already verified",
                order_id=internal_order_number or verification.razorpay_order_id,
                payment_id=verification.razorpay_payment_id,
            )

        # 5️⃣ insert payment row
        created_ts = payment_details.get(
            "created_at", int(datetime.utcnow().timestamp())
        )
        created_dt = datetime.fromtimestamp(created_ts)

        new_payment = Payment(
            razorpay_order_id=verification.razorpay_order_id,
            razorpay_payment_id=verification.razorpay_payment_id,
            razorpay_signature=verification.razorpay_signature,

            order_id=int(internal_order_id) if internal_order_id else None,
            order_number=internal_order_number,
            user_id=int(internal_user_id) if internal_user_id else None,

            amount=float(payment_details.get("amount", 0)) / 100.0,  # paise -> rupees
            currency=payment_details.get("currency", "INR"),
            status=payment_details.get("status", "captured"),
            payment_method=payment_details.get("method", None),
            email=payment_details.get("email", None),
            contact=payment_details.get("contact", None),
            notes_json=json.dumps(payment_details.get("notes", {})),

            created_at=created_dt,
            captured_at=(
                datetime.utcnow()
                if payment_details.get("status") == "captured"
                else None
            ),
        )

        db.add(new_payment)

        # 6️⃣ update local order row
        if order_row:
            if payment_details.get("status") in ["captured", "authorized"]:
                order_row.status = "confirmed"
            else:
                order_row.status = "pending"

            order_row.payment_method = payment_details.get("method", order_row.payment_method)
            order_row.updated_at = datetime.utcnow()

        db.commit()
        db.refresh(new_payment)

        print(f"✅ Payment saved in DB id={new_payment.id}")
        if order_row:
            print(f"✅ Order {order_row.order_number} marked as {order_row.status}")

        return PaymentVerificationResponse(
            success=True,
            message="Payment verified and stored",
            order_id=internal_order_number or verification.razorpay_order_id,
            payment_id=verification.razorpay_payment_id,
        )

    except Exception as e:
        print("❌ Unexpected error in /payment/verify:", e)
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Internal server error: {str(e)}"
        )
    finally:
        db.close()


# =============================================================================
# PAYMENT READ ROUTES
# =============================================================================
@app.get("/payments", response_model=PaymentListResponse)
def get_all_payments():
    db = SessionLocal()
    try:
        payments = db.query(Payment).order_by(Payment.created_at.desc()).all()

        payment_list = [
            PaymentResponse(
                id=p.id,
                razorpay_order_id=p.razorpay_order_id,
                razorpay_payment_id=p.razorpay_payment_id,
                order_number=p.order_number,
                user_id=p.user_id,
                amount=p.amount,
                currency=p.currency,
                status=p.status,
                payment_method=p.payment_method,
                created_at=p.created_at.isoformat() + "Z",
                captured_at=p.captured_at.isoformat() + "Z" if p.captured_at else None
            )
            for p in payments
        ]

        return PaymentListResponse(
            success=True,
            count=len(payment_list),
            payments=payment_list
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()


@app.get("/payments/user/{user_id}", response_model=PaymentListResponse)
def get_user_payments(user_id: int):
    db = SessionLocal()
    try:
        payments = db.query(Payment).filter(
            Payment.user_id == user_id
        ).order_by(Payment.created_at.desc()).all()

        payment_list = [
            PaymentResponse(
                id=p.id,
                razorpay_order_id=p.razorpay_order_id,
                razorpay_payment_id=p.razorpay_payment_id,
                order_number=p.order_number,
                user_id=p.user_id,
                amount=p.amount,
                currency=p.currency,
                status=p.status,
                payment_method=p.payment_method,
                created_at=p.created_at.isoformat() + "Z",
                captured_at=p.captured_at.isoformat() + "Z" if p.captured_at else None
            )
            for p in payments
        ]

        return PaymentListResponse(
            success=True,
            count=len(payment_list),
            payments=payment_list
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()


@app.get("/payments/{payment_id}", response_model=PaymentResponse)
def get_payment_by_id(payment_id: int):
    db = SessionLocal()
    try:
        payment = db.query(Payment).filter(Payment.id == payment_id).first()

        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")

        return PaymentResponse(
            id=payment.id,
            razorpay_order_id=payment.razorpay_order_id,
            razorpay_payment_id=payment.razorpay_payment_id,
            order_number=payment.order_number,
            user_id=payment.user_id,
            amount=payment.amount,
            currency=payment.currency,
            status=payment.status,
            payment_method=payment.payment_method,
            created_at=payment.created_at.isoformat() + "Z",
            captured_at=payment.captured_at.isoformat() + "Z" if payment.captured_at else None
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()


# =============================================================================
# ROOT / WELCOME
# =============================================================================
@app.get("/welcome")
def welcome(request: Request):
    return {"message": "Welcome to the Miraa Belle API"}

@app.get("/")
def root():
    return {
        "message": "Welcome to Miraa Belle API",
        "version": "1.0.0",
        "endpoints": {
            "auth": ["/login", "/signup"],
            "products": [
                "/products",
                "/products/search/{title}",
                "/products/category/{category}",
                "/products/categories/list"
            ],
            "orders": [
                "/orders (POST)",
                "/orders/{order_id}",
                "/orders/user/{user_id}",
                "/checkout/start"
            ],
            "contact": ["/api/contact"],
            "pages": ["/about", "/home"],
            "reviews": ["/reviews"],
            "payment": ["/checkout/start", "/payment/verify", "/payments"]
        }
    }


# =============================================================================
# RUN SERVER
# =============================================================================
if __name__ == "__main__":
    print("\n" + "="*80)
    print("🚀 STARTING MIRAA BELLE API SERVER")
    print("="*80)
    print(f"📍 Database: {DATABASE_URL}")
    print(f"🌐 Server will run on: http://localhost:8000")
    print(f"📚 API Docs: http://localhost:8000/docs")
    print(f"📖 ReDoc: http://localhost:8000/redoc")
    print("="*80 + "\n")

    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)