"""ORM model for users: account, password hash, verification state, billing address and payment alias."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Nullable for OAuth-only users who have no password set.
    hashed_password: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(tz=timezone.utc),
    )

    # Primary identifier — required, unique
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    billing_address_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Payment (vendor-neutral — currently Worldline)
    payment_customer_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    payment_card_info_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_subscription_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    subscription_status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Email verification
    email_verification_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Session revocation — set on logout so tokens issued before this timestamp are rejected
    logged_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Invite revocation — set when this user is removed from an org, so any
    # invite token issued before it is refused. Invites are stateless signed
    # payloads with a 7-day life and no DB record, so without this a removed
    # member could re-open their original invite link and rejoin at the original
    # role. Same mechanism as logged_out_at, applied to invites.
    org_membership_revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Organisation (for team-seat tiers)
    org_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True)
    # Role within the org: owner | admin | member | viewer
    org_role: Mapped[str] = mapped_column(String(32), nullable=False, default="member")

    org: Mapped["Organization | None"] = relationship("Organization", back_populates="users", foreign_keys=[org_id])  # noqa: F821
    oauth_accounts: Mapped[list["OAuthAccount"]] = relationship("OAuthAccount", back_populates="user", cascade="all, delete-orphan")  # noqa: F821
    org_memberships: Mapped[list["OrgMember"]] = relationship("OrgMember", back_populates="user", cascade="all, delete-orphan")  # noqa: F821

    @property
    def tier(self) -> str:
        if self.is_superadmin:
            return "superadmin"
        if self.org is not None:
            return self.org.tier
        return "free"
