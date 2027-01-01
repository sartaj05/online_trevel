"""Typed request and response contracts for the native FastAPI API."""

from datetime import date
import re

from pydantic import BaseModel, Field, field_validator


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
    request_id: str


class DestinationOut(BaseModel):
    id: int
    slug: str
    name: str
    state: str
    description: str
    price: int
    duration: str
    category: str
    image: str
    latitude: float | None = None
    longitude: float | None = None
    timezone: str | None = None
    external_place_id: str | None = None
    data_source: str = "curated"
    last_synced_at: str | None = None


class DestinationPage(BaseModel):
    items: list[DestinationOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=50)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class DestinationAdminIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    state: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=20, max_length=1000)
    price: int = Field(gt=0, le=10_000_000)
    duration: str = Field(min_length=2, max_length=40)
    category: str = Field(min_length=2, max_length=60)
    image: str = Field(min_length=2, max_length=255, pattern=r"^[^/\\]+$")
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    timezone: str | None = Field(default="Asia/Kolkata", max_length=60)
    external_place_id: str | None = Field(default=None, max_length=255)
    data_source: str = Field(default="curated", min_length=2, max_length=40)


class DestinationAdminRecordIn(DestinationAdminIn):
    slug: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class DestinationBulkIn(BaseModel):
    items: list[DestinationAdminRecordIn] = Field(min_length=1, max_length=100)


class DestinationBulkOut(BaseModel):
    status: str
    processed: int = Field(ge=0)


class ProviderCacheStatsOut(BaseModel):
    total_entries: int = Field(ge=0)
    providers: dict[str, int]
    oldest: str | None = None
    newest: str | None = None


class AuditLogOut(BaseModel):
    id: int
    action: str
    entity_type: str
    entity_id: int | None = None
    details: dict[str, object] = Field(default_factory=dict)
    created_at: str


class AuditLogPage(BaseModel):
    items: list[AuditLogOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class AdminTopDestinationOut(BaseModel):
    name: str
    count: int = Field(ge=0)


class AdminSummaryOut(BaseModel):
    bookings_by_status: dict[str, int]
    top_destinations: list[AdminTopDestinationOut]
    contact_messages: int = Field(ge=0)
    newsletter_subscribers: int = Field(ge=0)
    approved_reviews: int = Field(ge=0)
    unread_contact_messages: int = Field(default=0, ge=0)
    pending_cancellations: int = Field(default=0, ge=0)


class CacheClearOut(BaseModel):
    status: str
    removed_entries: int = Field(ge=0)


class CachePruneOut(BaseModel):
    status: str
    removed_entries: int = Field(ge=0)
    max_age_seconds: int = Field(gt=0)


class ReviewSummary(BaseModel):
    count: int = Field(ge=0)
    average: float = Field(ge=0, le=5)


class ReviewOut(BaseModel):
    id: int
    full_name: str
    rating: int = Field(ge=1, le=5)
    comment: str
    created_at: str
    helpful_count: int = Field(ge=0)


class ReviewCreateIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=10, max_length=1000)


class ReviewHelpfulOut(BaseModel):
    review_id: int
    helpful_count: int = Field(ge=0)


class ReviewReportIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class ReviewReportOut(BaseModel):
    review_id: int
    status: str
    created: bool


class ReviewModerationIn(BaseModel):
    approved: bool


class ReviewModerationOut(BaseModel):
    id: int
    approved: bool


class AdminReviewReportOut(BaseModel):
    id: int
    review_id: int
    full_name: str
    comment: str
    destination_name: str
    reason: str
    status: str
    created_at: str


class AdminReviewReportPage(BaseModel):
    items: list[AdminReviewReportOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class ReviewReportStatusIn(BaseModel):
    status: str = Field(pattern="^(open|resolved|dismissed)$")


class ReviewReportStatusOut(BaseModel):
    id: int
    status: str


class ReviewPage(BaseModel):
    items: list[ReviewOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=50)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class DestinationDetailOut(DestinationOut):
    reviews: ReviewSummary


class WeatherDayOut(BaseModel):
    date: str
    weather_code: int | None = None
    minimum_celsius: float | None = None
    maximum_celsius: float | None = None
    precipitation_probability: int | None = Field(default=None, ge=0, le=100)


class WeatherOut(BaseModel):
    destination: str
    provider: str
    timezone: str
    cached: bool = False
    stale: bool = False
    days: list[WeatherDayOut]


class AttractionOut(BaseModel):
    provider: str
    external_id: str
    name: str
    description: str
    latitude: float | None = None
    longitude: float | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    image_url: str | None = None
    source_url: str | None = None


class AttractionsOut(BaseModel):
    destination: str
    provider: str
    configured: bool
    cached: bool = False
    stale: bool = False
    items: list[AttractionOut]


class NewsArticleOut(BaseModel):
    provider: str
    external_id: str
    title: str
    source: str
    url: str
    published_at: str
    summary: str | None = None


class DestinationNewsOut(BaseModel):
    destination: str
    query: str
    provider: str
    configured: bool
    cached: bool = False
    stale: bool = False
    safety_status: str = Field(pattern="^(unknown|clear|caution|restricted)$")
    safety_label: str
    safety_notice: str
    signals: list[str] = Field(default_factory=list)
    items: list[NewsArticleOut]


class DestinationInsightsOut(BaseModel):
    destination: str
    weather: WeatherOut | None = None
    attractions: AttractionsOut


class PlaceSuggestionOut(BaseModel):
    provider: str
    external_id: str
    name: str
    address: str
    latitude: float | None = None
    longitude: float | None = None
    map_url: str | None = None


class PlaceSearchOut(BaseModel):
    query: str
    provider: str
    configured: bool
    items: list[PlaceSuggestionOut]


class DestinationSuggestionOut(BaseModel):
    id: int
    slug: str
    name: str
    state: str
    category: str
    price: int
    image: str


class DestinationSuggestionsOut(BaseModel):
    query: str
    source: str = "local"
    items: list[DestinationSuggestionOut]


class DestinationCategoriesOut(BaseModel):
    items: list[str]


class DestinationFiltersOut(BaseModel):
    categories: list[str]
    min_price: int = Field(ge=0)
    max_price: int = Field(ge=0)


class DestinationStatsOut(BaseModel):
    total: int = Field(ge=0)
    categories: dict[str, int] = Field(default_factory=dict)
    min_price: int = Field(ge=0)
    max_price: int = Field(ge=0)


class SavedTripOut(BaseModel):
    id: int
    destination_id: int
    slug: str
    name: str
    state: str
    category: str
    price: int = Field(gt=0)
    duration: str
    image: str
    created_at: str


class SavedTripPage(BaseModel):
    items: list[SavedTripOut]
    total: int = Field(ge=0)


class SavedTripActionOut(BaseModel):
    destination_id: int
    saved: bool


class DestinationRecommendationOut(BaseModel):
    slug: str
    name: str
    state: str
    category: str
    price: int = Field(gt=0)
    duration: str
    image: str
    reason: str


class DestinationRecommendationsOut(BaseModel):
    destination: str
    items: list[DestinationRecommendationOut]


class DestinationSearchOut(BaseModel):
    query: str
    local: list[DestinationSuggestionOut]
    external: list[PlaceSuggestionOut]
    external_configured: bool


class BookingRulesOut(BaseModel):
    min_departure: str
    max_departure: str
    max_travelers: int = Field(ge=1, le=20)
    currency: str = "INR"


class BookingQuoteOut(BaseModel):
    destination_id: int
    destination: str
    travelers: int = Field(ge=1, le=20)
    unit_price: int = Field(gt=0)
    total: int = Field(gt=0)
    currency: str = "INR"


class BookingLookupIn(BaseModel):
    reference: str = Field(min_length=9, max_length=20, pattern=r"^TRV-\d{5,}$")
    email: str = Field(min_length=5, max_length=254)

    @field_validator("reference")
    @classmethod
    def normalize_reference(cls, value):
        return value.strip().upper()

    @field_validator("email")
    @classmethod
    def normalize_lookup_email(cls, value):
        value = value.strip().lower()
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("enter a valid email address")
        return value


class BookingLookupOut(BaseModel):
    reference: str
    destination: str
    status: str
    departure_date: str
    travelers: int = Field(ge=1, le=20)
    quoted_amount: int = Field(ge=0)


class BookingCreateIn(BaseModel):
    destination_id: int = Field(ge=1)
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    phone: str = Field(min_length=7, max_length=20)
    travelers: int = Field(ge=1, le=20)
    departure_date: date
    notes: str = Field(default="", max_length=1000)
    website: str = Field(default="", max_length=120)
    turnstile_token: str = Field(default="", max_length=2048)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        value = value.strip().lower()
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("enter a valid email address")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value):
        value = value.strip()
        if not re.fullmatch(r"[+()\-\s\d]{7,20}", value):
            raise ValueError("enter a valid phone number")
        return value


class ContactIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    subject: str = Field(default="General enquiry", max_length=120)
    message: str = Field(min_length=20, max_length=2000)
    website: str = Field(default="", max_length=120)
    turnstile_token: str = Field(default="", max_length=2048)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("enter a valid email address")
        return value.strip().lower()


class ContactOut(BaseModel):
    id: int
    status: str


class ContactMessageOut(BaseModel):
    id: int
    full_name: str
    email: str
    subject: str
    message: str
    status: str
    created_at: str


class ContactMessagePage(BaseModel):
    items: list[ContactMessageOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class ContactStatusOut(BaseModel):
    id: int
    status: str


class AdminNewsletterOut(BaseModel):
    id: int
    email: str
    active: bool
    subscribed_at: str


class AdminNewsletterPage(BaseModel):
    items: list[AdminNewsletterOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class AdminReviewOut(BaseModel):
    id: int
    full_name: str
    destination_name: str
    rating: int = Field(ge=1, le=5)
    comment: str
    approved: bool
    created_at: str
    helpful_count: int = Field(ge=0)


class AdminReviewPage(BaseModel):
    items: list[AdminReviewOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class NewsletterActionIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("enter a valid email address")
        return value.strip().lower()


class ActionOut(BaseModel):
    status: str


class CancellationIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower()


class CancellationOut(BaseModel):
    id: int
    status: str


class AdminCancellationOut(BaseModel):
    id: int
    booking_id: int
    full_name: str
    email: str
    destination_name: str
    reason: str
    status: str
    created_at: str


class AdminCancellationPage(BaseModel):
    items: list[AdminCancellationOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class CancellationStatusIn(BaseModel):
    status: str = Field(pattern="^(requested|approved|rejected)$")


class CancellationStatusOut(BaseModel):
    id: int
    status: str


class BookingOut(BaseModel):
    id: int
    destination_id: int
    full_name: str
    email: str
    travelers: int
    departure_date: str
    quoted_amount: int
    status: str
    payment_token: str | None = None


class PaymentAccessIn(BaseModel):
    token: str = Field(min_length=64, max_length=128)


class PaymentOrderOut(BaseModel):
    booking_id: int
    reference: str
    key_id: str
    order_id: str
    amount: int = Field(gt=0)
    currency: str
    status: str


class PaymentVerifyIn(PaymentAccessIn):
    razorpay_order_id: str = Field(min_length=1, max_length=80)
    razorpay_payment_id: str = Field(min_length=1, max_length=80)
    razorpay_signature: str = Field(min_length=1, max_length=256)


class PaymentFailureIn(PaymentAccessIn):
    razorpay_order_id: str = Field(min_length=1, max_length=80)
    reason: str = Field(default="payment_not_completed", max_length=500)


class PaymentStatusOut(BaseModel):
    booking_id: int
    reference: str
    order_id: str
    payment_id: str | None = None
    amount: int = Field(gt=0)
    currency: str
    status: str


class PaymentRefundIn(BaseModel):
    amount: int | None = Field(default=None, gt=0)
    reason: str = Field(default="booking_cancellation", max_length=500)


class PaymentRefundOut(BaseModel):
    id: int
    payment_order_id: int
    provider_refund_id: str | None = None
    amount: int = Field(gt=0)
    currency: str
    status: str
    reason: str | None = None
    created_at: str


class AdminPaymentOut(BaseModel):
    id: int
    booking_id: int
    reference: str
    full_name: str
    email: str
    destination_name: str
    provider: str
    provider_order_id: str | None = None
    provider_payment_id: str | None = None
    amount: int = Field(gt=0)
    refunded_amount: int = Field(ge=0)
    currency: str
    status: str
    created_at: str
    paid_at: str | None = None


class AdminPaymentPage(BaseModel):
    items: list[AdminPaymentOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class PaymentWebhookOut(BaseModel):
    status: str


class AvailabilitySetIn(BaseModel):
    destination_id: int = Field(ge=1)
    departure_date: date
    capacity: int = Field(ge=1, le=100_000)


class AvailabilityOut(BaseModel):
    destination_id: int
    destination: str
    departure_date: str
    capacity: int | None = None
    reserved_travelers: int = Field(ge=0)
    available_travelers: int | None = None
    status: str


class BookingStatusIn(BaseModel):
    status: str = Field(pattern="^(pending|confirmed|cancelled|completed)$")


class BookingStatusOut(BaseModel):
    id: int
    status: str


class AdminBookingOut(BookingOut):
    destination_name: str
    destination_state: str


class AdminBookingPage(BaseModel):
    items: list[AdminBookingOut]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class HealthOut(BaseModel):
    status: str
    service: str = "roamly"
    version: str
    database: str | None = None
    environment: str | None = None
    uptime_seconds: int | None = Field(default=None, ge=0)


class ProviderHealthOut(BaseModel):
    weather: str
    attractions: str
    places: str
    news: str
    payments: str


class APIMetaOut(BaseModel):
    name: str
    version: str
    api_version: str
    docs_url: str
    providers: dict[str, str] = Field(default_factory=dict)
