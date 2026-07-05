from datetime import datetime, timezone
import os
import secrets

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
import bcrypt
from email_validator import validate_email, EmailNotValidError

app = Flask(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "instance", "data.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")
app.config["SECURITY_PASSWORD_SALT"] = os.environ.get("SECURITY_PASSWORD_SALT", "password-salt-change-me")
app.config["LOGIN_DISABLED"] = False

# Email config (dev-friendly). Replace with real SMTP in production.
app.config["EMAIL_FROM"] = os.environ.get("EMAIL_FROM", "no-reply@chainwatch.local")
app.config["EMAIL_VERIFY_BASE_URL"] = os.environ.get("EMAIL_VERIFY_BASE_URL", "http://127.0.0.1:5000")
app.config["EMAIL_RESET_BASE_URL"] = os.environ.get("EMAIL_RESET_BASE_URL", "http://127.0.0.1:5000")

db = SQLAlchemy(app)

# Auth
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"


# ── Helpers ───────────────────────────────────────────────────────────────────
def url_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"])


def send_email_via_default_client(to_email: str, subject: str, body: str) -> None:
    """
    Production note:
    - Flask cannot open the user's default email client directly for security reasons.
    - This function stores an "email://open" style mailto link on the server and prints it.
    - In a real deployment, you should send via SMTP (Flask-Mail) or a transactional provider.
    """
    # mailto links are client-side; we'll display them on the verification/reset pages.
    # We still log them for convenience.
    mailto = (
        f"mailto:{to_email}"
        f"?subject={subject}"
        f"&body={body.replace('\\n', '%0D%0A')}"
    )
    # Log for developer visibility
    print("MAILTO:", mailto)


def normalize_email(email: str) -> str:
    try:
        # RFC-compliant validation + normalization
        v = validate_email(email, check_deliverability=False)
        return v.email.lower().strip()
    except EmailNotValidError as e:
        raise ValueError(str(e))


def hash_password(password: str) -> str:
    pw = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(pw, salt)
    return hashed.decode("utf-8")


def check_password(stored_hash: str, password: str) -> bool:
    if not stored_hash:
        return False
    return bcrypt.checkpw(password.encode("utf-8"), stored_hash.encode("utf-8"))


def generate_token(purpose: str, user_id: int) -> str:
    s = url_serializer()
    return s.dumps({"p": purpose, "uid": user_id})


def verify_token(purpose: str, token: str, max_age_seconds: int) -> int | None:
    s = url_serializer()
    try:
        data = s.loads(token, max_age=max_age_seconds)
        if data.get("p") != purpose:
            return None
        uid = int(data.get("uid"))
        return uid
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return None


# ── Models ────────────────────────────────────────────────────────────────────
class Supplier(db.Model):
    __tablename__ = "supplier"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    country = db.Column(db.String(80), nullable=False)
    otd = db.Column(db.Float, nullable=False, default=100.0)
    risk_level = db.Column(db.String(10), nullable=False, default="LOW")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "country": self.country,
            "otd": round(self.otd, 1),
            "risk_level": self.risk_level,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Order(db.Model):
    __tablename__ = "order"

    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"), nullable=True)
    on_time = db.Column(db.Boolean, nullable=False, default=True)
    stockout = db.Column(db.Boolean, nullable=False, default=False)
    risk_score = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "supplier_id": self.supplier_id,
            "on_time": self.on_time,
            "stockout": self.stockout,
            "risk_score": self.risk_score,
        }


class User(db.Model, UserMixin):
    __tablename__ = "user"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.Text, nullable=False)
    is_email_verified = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def set_password(self, password: str) -> None:
        self.password_hash = hash_password(password)

    def check_password(self, password: str) -> bool:
        return check_password(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id: str):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


# ── Forms ───────────────────────────────────────────────────────────────────
PASSWORD_MIN_LEN = 8


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log in")


class SignupForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(min=2, max=120)])
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(),
            Length(min=PASSWORD_MIN_LEN, max=128),
        ],
    )
    confirm_password = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Create account")


class RequestPasswordResetForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    submit = SubmitField("Send reset link")


class ResetPasswordForm(FlaskForm):
    password = PasswordField(
        "New password",
        validators=[
            DataRequired(),
            Length(min=PASSWORD_MIN_LEN, max=128),
        ],
    )
    confirm_password = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Reset password")


# ── Dashboard helpers ──────────────────────────────────────────────────────
def compute_kpis():
    total_orders = Order.query.count()
    on_time_count = Order.query.filter_by(on_time=True).count()
    avg_otd = round((on_time_count / total_orders * 100) if total_orders else 0, 1)
    stockouts = Order.query.filter_by(stockout=True).count()
    avg_risk = db.session.query(func.avg(Order.risk_score)).scalar() or 0

    return {
        "total_orders": total_orders,
        "avg_otd": avg_otd,
        "stockouts": stockouts,
        "avg_risk": round(avg_risk, 1),
    }


def compute_otd_trend(weeks=8):
    """Return per-week OTD % for the last N weeks (synthetic if no data)."""
    rows = Order.query.order_by(Order.id).all()
    if not rows:
        return [60, 65, 70, 75, 77, 80, 84, 85]

    chunk = max(1, len(rows) // weeks)
    trend = []
    for index in range(weeks):
        batch = rows[index * chunk : (index + 1) * chunk]
        if not batch:
            batch = rows
        pct = round(sum(1 for order in batch if order.on_time) / len(batch) * 100, 1)
        trend.append(pct)
    return trend


def compute_supplier_summary(suppliers=None):
    supplier_rows = (
        suppliers
        if suppliers is not None
        else [supplier.to_dict() for supplier in Supplier.query.order_by(Supplier.created_at.desc()).all()]
    )

    if not supplier_rows:
        return {
            "total_suppliers": 0,
            "high_risk_suppliers": 0,
            "avg_supplier_otd": 0.0,
            "countries_covered": 0,
        }

    total_suppliers = len(supplier_rows)
    avg_supplier_otd = round(sum(float(supplier["otd"]) for supplier in supplier_rows) / total_suppliers, 1)
    high_risk_suppliers = sum(1 for supplier in supplier_rows if str(supplier["risk_level"]).upper() == "HIGH")
    countries_covered = len({str(supplier["country"]).strip().lower() for supplier in supplier_rows if supplier["country"]})

    return {
        "total_suppliers": total_suppliers,
        "high_risk_suppliers": high_risk_suppliers,
        "avg_supplier_otd": avg_supplier_otd,
        "countries_covered": countries_covered,
    }


def build_alerts(kpis, supplier_summary, suppliers):
    alerts = []

    if not suppliers:
        alerts.append(
            {
                "severity": "info",
                "title": "No suppliers loaded",
                "message": "Add suppliers to unlock search, export, and risk monitoring.",
                "category": "onboarding",
            }
        )
        return alerts

    if kpis["avg_otd"] < 90:
        alerts.append(
            {
                "severity": "warning",
                "title": "OTD is below target",
                "message": f"Current on-time delivery is {kpis['avg_otd']}%, which is below the 90% target.",
                "category": "performance",
            }
        )

    if kpis["stockouts"] > 0:
        alerts.append(
            {
                "severity": "warning",
                "title": "Stockouts detected",
                "message": f"{kpis['stockouts']} stockout event(s) were recorded in the latest order set.",
                "category": "inventory",
            }
        )

    if supplier_summary["high_risk_suppliers"] > 0:
        alerts.append(
            {
                "severity": "critical",
                "title": "High-risk suppliers require attention",
                "message": f"{supplier_summary['high_risk_suppliers']} supplier(s) are marked HIGH risk. Review mitigation plans this week.",
                "category": "suppliers",
            }
        )

    low_otd_suppliers = sorted(suppliers, key=lambda supplier: supplier["otd"])[:3]
    if low_otd_suppliers and low_otd_suppliers[0]["otd"] < 80:
        top_supplier = low_otd_suppliers[0]
        alerts.append(
            {
                "severity": "warning",
                "title": "Supplier performance is slipping",
                "message": f"{top_supplier['name']} is currently at {top_supplier['otd']}% OTD in {top_supplier['country']}.",
                "category": "supplier-health",
            }
        )

    if not alerts:
        alerts.append(
            {
                "severity": "success",
                "title": "Operations look stable",
                "message": "No major supplier or delivery risks are currently flagged by the dashboard.",
                "category": "status",
            }
        )

    return alerts[:5]


def risk_weight(risk_level):
    weights = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
    return weights.get(str(risk_level).upper(), 1)


def build_supplier_watchlist(suppliers, limit=3):
    ranked_suppliers = sorted(
        suppliers,
        key=lambda supplier: (
            -risk_weight(supplier["risk_level"]),
            float(supplier["otd"]),
            str(supplier["name"]).lower(),
        ),
    )

    watchlist = []
    for supplier in ranked_suppliers[:limit]:
        risk_level = str(supplier["risk_level"]).upper()
        otd = float(supplier["otd"])
        if risk_level == "HIGH" and otd < 80:
            reason = "High risk and below the 80% delivery threshold."
        elif risk_level == "HIGH":
            reason = "Marked HIGH risk and should be reviewed this week."
        elif otd < 85:
            reason = "OTD is below target and needs a corrective plan."
        elif risk_level == "MEDIUM":
            reason = "Medium risk with room for improvement."
        else:
            reason = "Stable supplier, but still worth monitoring."

        watchlist.append(
            {
                "id": supplier["id"],
                "name": supplier["name"],
                "country": supplier["country"],
                "otd": round(otd, 1),
                "risk_level": risk_level,
                "reason": reason,
            }
        )

    return watchlist


def build_ai_insights(dashboard, question=""):
    kpis = dashboard.get("kpis", {})
    supplier_summary = dashboard.get("supplier_summary", {})
    suppliers = dashboard.get("suppliers", [])
    trend = dashboard.get("trend", [])
    question_text = (question or "").strip()

    average_otd = float(kpis.get("avg_otd", 0) or 0)
    total_orders = int(kpis.get("total_orders", 0) or 0)
    stockouts = int(kpis.get("stockouts", 0) or 0)
    avg_risk = float(kpis.get("avg_risk", 0) or 0)
    total_suppliers = int(supplier_summary.get("total_suppliers", 0) or 0)
    high_risk_suppliers = int(supplier_summary.get("high_risk_suppliers", 0) or 0)

    trend_start = float(trend[0]) if trend else average_otd
    trend_end = float(trend[-1]) if trend else average_otd
    trend_delta = round(trend_end - trend_start, 1)
    trend_direction = "up" if trend_delta > 0 else ("down" if trend_delta < 0 else "flat")

    watchlist = build_supplier_watchlist(suppliers)
    focus_supplier = watchlist[0] if watchlist else None

    recommendations = []
    if average_otd < 90:
        recommendations.append("Prioritize carriers and lanes that are dragging on-time delivery below target.")
    if stockouts > 0:
        recommendations.append("Increase safety stock review cadence because stockouts are already appearing.")
    if high_risk_suppliers > 0:
        recommendations.append("Schedule mitigation reviews for every HIGH-risk supplier this week.")
    if trend_direction == "down":
        recommendations.append("Delivery momentum is softening, so confirm the top decline drivers before the next cycle.")
    if not recommendations:
        recommendations.append("Keep the current controls in place and monitor weekly for drift.")
    if focus_supplier:
        recommendations.append(f"Put {focus_supplier['name']} on the watchlist because it is the clearest risk signal.")

    if question_text:
        question_lower = question_text.lower()
        if any(keyword in question_lower for keyword in ["supplier", "vendor", "who"]):
            if focus_supplier:
                answer = (
                    f"{focus_supplier['name']} in {focus_supplier['country']} is the supplier to watch. "
                    f"It is rated {focus_supplier['risk_level']} risk and sits at {focus_supplier['otd']}% OTD. "
                    f"{focus_supplier['reason']}"
                )
            else:
                answer = "There are no suppliers loaded yet, so there is nothing for the assistant to rank."
        elif any(keyword in question_lower for keyword in ["risk", "urgent", "problem", "issue"]):
            if high_risk_suppliers:
                answer = (
                    f"There are {high_risk_suppliers} HIGH-risk suppliers, plus {stockouts} stockout event(s). "
                    f"That is the strongest signal to act on right now."
                )
            else:
                answer = "No HIGH-risk suppliers are currently flagged, and the network looks relatively balanced."
        elif any(keyword in question_lower for keyword in ["trend", "delivery", "otd", "performance"]):
            answer = (
                f"OTD is at {average_otd}% across {total_orders} orders. "
                f"The recent trend is moving {trend_direction} by {abs(trend_delta)} points over the latest window."
            )
        elif any(keyword in question_lower for keyword in ["cost", "save", "budget"]):
            answer = (
                "The best cost lever is reducing disruption exposure: fewer stockouts, better delivery discipline, "
                "and faster mitigation for the riskiest suppliers."
            )
        else:
            answer = (
                f"AI summary: {average_otd}% OTD, {stockouts} stockout(s), {high_risk_suppliers} high-risk suppliers, "
                f"and an average risk score of {avg_risk}/100. "
                f"Focus on the watchlist and keep an eye on the trend moving {trend_direction}."
            )
    else:
        if focus_supplier:
            answer = (
                f"ChainWatch sees {average_otd}% on-time delivery across {total_suppliers} suppliers. "
                f"The top watchlist item is {focus_supplier['name']} because it is the clearest risk signal."
            )
        else:
            answer = (
                f"ChainWatch sees {average_otd}% on-time delivery across {total_suppliers} suppliers. "
                "Load suppliers to unlock the watchlist and AI recommendations."
            )

    confidence = 72
    if total_suppliers:
        confidence += 6
    if total_orders:
        confidence += 6
    if average_otd >= 90:
        confidence += 5
    if high_risk_suppliers == 0:
        confidence += 3
    confidence = min(96, confidence)

    headline = "Operations look stable" if average_otd >= 90 and high_risk_suppliers == 0 else "AI is flagging delivery pressure"

    return {
        "headline": headline,
        "summary": (
            f"AI reviewed {total_suppliers} suppliers and {total_orders} orders. "
            f"It sees {stockouts} stockout(s), {high_risk_suppliers} HIGH-risk supplier(s), and a trend that is {trend_direction}."
        ),
        "answer": answer,
        "confidence": confidence,
        "recommendations": recommendations[:4],
        "watchlist": watchlist,
        "signals": {
            "trend_direction": trend_direction,
            "trend_delta": trend_delta,
            "avg_risk": round(avg_risk, 1),
            "stockouts": stockouts,
        },
    }


def build_dashboard_payload():
    suppliers = [supplier.to_dict() for supplier in Supplier.query.order_by(Supplier.created_at.desc()).all()]
    kpis = compute_kpis()
    trend = compute_otd_trend()
    supplier_summary = compute_supplier_summary(suppliers)
    alerts = build_alerts(kpis, supplier_summary, suppliers)

    dashboard = {
        "kpis": kpis,
        "trend": trend,
        "suppliers": suppliers,
        "supplier_summary": supplier_summary,
        "alerts": alerts,
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }
    dashboard["ai"] = build_ai_insights(dashboard)
    return dashboard


def validate_supplier_payload(data):
    name = (data.get("name") or "").strip()
    country = (data.get("country") or "").strip()
    otd = data.get("otd", 100)
    risk_level = (data.get("risk_level") or "LOW").upper()

    errors = {}
    if not name:
        errors["name"] = "Supplier name is required."
    if not country:
        errors["country"] = "Country is required."

    try:
        otd = float(otd)
        if not (0 <= otd <= 100):
            errors["otd"] = "OTD must be between 0 and 100."
    except (TypeError, ValueError):
        errors["otd"] = "OTD must be a number."

    if risk_level not in ("LOW", "MEDIUM", "HIGH"):
        errors["risk_level"] = "Risk level must be LOW, MEDIUM, or HIGH."

    return errors, name, country, otd, risk_level


# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/")
@login_required
def index():
    dashboard = build_dashboard_payload()
    return render_template("app.html", dashboard=dashboard)


@app.route("/overview")
@login_required
def overview():
    return redirect(url_for("index"))


# ── Auth pages ─────────────────────────────────────────────────────────────
def require_email_verified(view_func):
    def wrapper(*args, **kwargs):
        if current_user.is_authenticated and not getattr(current_user, "is_email_verified", False):
            return redirect(url_for("email_verification"))
        return view_func(*args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return login_required(wrapper)


@app.route("/auth/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    form = LoginForm()
    if form.validate_on_submit():
        email = (form.email.data or "").strip()
        try:
            email_norm = normalize_email(email)
        except ValueError:
            form.email.errors.append("Please enter a valid email.")
            return render_template("auth/login.html", form=form)

        user = User.query.filter_by(email=email_norm).first()
        if not user or not user.check_password(form.password.data):
            flash("Invalid email or password.", "error")
            return render_template("auth/login.html", form=form), 401

        login_user(user)
        return redirect(url_for("email_verification" if not user.is_email_verified else "index"))
    return render_template("auth/login.html", form=form)


@app.route("/auth/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    form = SignupForm()
    if form.validate_on_submit():
        name = (form.name.data or "").strip()
        email_raw = (form.email.data or "").strip()

        try:
            email_norm = normalize_email(email_raw)
        except ValueError:
            form.email.errors.append("Please enter a valid email address.")
            return render_template("auth/signup.html", form=form)

        # Password strength (simple production-grade-ish checks)
        password = form.password.data or ""
        pw_errors = []
        if len(password) < PASSWORD_MIN_LEN:
            pw_errors.append(f"Password must be at least {PASSWORD_MIN_LEN} characters.")
        if not any(c.islower() for c in password):
            pw_errors.append("Password must include a lowercase letter.")
        if not any(c.isupper() for c in password):
            pw_errors.append("Password must include an uppercase letter.")
        if not any(c.isdigit() for c in password):
            pw_errors.append("Password must include a number.")
        if not any(c in "!@#$%^&*()-_=+[]{};:,.?/\\|" for c in password):
            pw_errors.append("Password must include a special character.")

        if pw_errors:
            for err in pw_errors:
                form.password.errors.append(err)
            return render_template("auth/signup.html", form=form), 422

        existing = User.query.filter_by(email=email_norm).first()
        if existing:
            flash("An account with this email already exists. Please log in.", "error")
            return redirect(url_for("login"))

        user = User(name=name, email=email_norm, is_email_verified=False)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        # Send verification email
        token = generate_token("verify_email", user.id)
        verify_url = f'{app.config["EMAIL_VERIFY_BASE_URL"]}{url_for("verify_email", token=token, _external=False)}'
        body = f"Welcome to ChainWatch, {user.name}!\n\nVerify your email:\n{verify_url}\n\nIf you didn't create an account, you can ignore this email."
        send_email_via_default_client(user.email, "Verify your ChainWatch account", body)

        # Let the user know to check email
        return redirect(url_for("email_verification"))

    return render_template("auth/signup.html", form=form)


@app.route("/auth/verify-email")
@login_required
def email_verification():
    token_hint = None
    if current_user.is_authenticated and not current_user.is_email_verified:
        # Regenerate a new token for display only
        token_hint = generate_token("verify_email", current_user.id)
    return render_template("auth/email_verification.html", token_hint=token_hint)


@app.route("/auth/verify-email/<token>")
@login_required
def verify_email(token: str):
    uid = verify_token("verify_email", token, max_age_seconds=60 * 60 * 24)
    if not uid:
        flash("Verification link is invalid or expired.", "error")
        return redirect(url_for("email_verification"))

    user = db.session.get(User, uid)
    if not user:
        flash("Verification link is invalid.", "error")
        return redirect(url_for("email_verification"))

    user.is_email_verified = True
    db.session.commit()

    flash("Email verified! Welcome.", "success")
    # If current user mismatch, log in the verified user
    if not current_user.is_authenticated or current_user.id != user.id:
        login_user(user)
    return redirect(url_for("index"))


@app.route("/auth/logout", methods=["POST", "GET"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/auth/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    form = RequestPasswordResetForm()
    if form.validate_on_submit():
        email_raw = (form.email.data or "").strip()
        try:
            email_norm = normalize_email(email_raw)
        except ValueError:
            flash("If your email exists, we'll send a reset link.", "info")
            return redirect(url_for("forgot_password"))

        user = User.query.filter_by(email=email_norm).first()
        # Always show success regardless of whether user exists (prevents account enumeration)
        if user:
            token = generate_token("reset_password", user.id)
            reset_url = f'{app.config["EMAIL_RESET_BASE_URL"]}{url_for("reset_password", token=token, _external=False)}'
            body = f"Reset your ChainWatch password:\n{reset_url}\n\nIf you didn't request this, you can ignore this email."
            send_email_via_default_client(user.email, "Reset your ChainWatch password", body)

        flash("If your email exists, we sent a reset link.", "success")
        return redirect(url_for("login"))
    return render_template("auth/forgot_password.html", form=form)


@app.route("/auth/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    form = ResetPasswordForm()
    uid = verify_token("reset_password", token, max_age_seconds=60 * 60)
    if not uid:
        flash("Reset link is invalid or expired.", "error")
        return redirect(url_for("forgot_password"))

    user = db.session.get(User, uid)

    if form.validate_on_submit():
        user.set_password(form.password.data or "")
        db.session.commit()
        flash("Password reset successful. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("auth/reset_password.html", form=form)


# ── Supplier API ─────────────────────────────────────────────────────────────
@app.route("/api/suppliers", methods=["GET"])
@login_required
def get_suppliers():
    suppliers = Supplier.query.order_by(Supplier.created_at.desc()).all()
    return jsonify([supplier.to_dict() for supplier in suppliers])


@app.route("/api/suppliers", methods=["POST"])
@login_required
def add_supplier():
    data = request.get_json(silent=True) or {}
    errors, name, country, otd, risk_level = validate_supplier_payload(data)

    if errors:
        return jsonify({"ok": False, "errors": errors}), 422

    supplier = Supplier(name=name, country=country, otd=otd, risk_level=risk_level)
    db.session.add(supplier)
    db.session.commit()
    return jsonify({"ok": True, "supplier": supplier.to_dict()}), 201


@app.route("/api/suppliers/<int:sid>", methods=["DELETE"])
@login_required
def delete_supplier(sid):
    supplier = db.session.get(Supplier, sid)
    if not supplier:
        abort(404)
    db.session.delete(supplier)
    db.session.commit()
    return jsonify({"ok": True, "deleted_id": sid})


# ── AI API ────────────────────────────────────────────────────────────────────
@app.route("/api/ai/insights", methods=["GET", "POST"])
@login_required
def api_ai_insights():
    data = request.get_json(silent=True) or {}
    question = (request.args.get("question") or data.get("question") or "").strip()
    dashboard = build_dashboard_payload()
    ai = build_ai_insights(dashboard, question)
    return jsonify({"ok": True, "question": question, "ai": ai})


# ── Simulation API ────────────────────────────────────────────────────────────
@app.route("/api/simulate", methods=["POST"])
@login_required
def simulate():
    data = request.get_json(silent=True) or {}
    try:
        delay = int(data.get("delay", 50))
    except (TypeError, ValueError):
        delay = 50

    try:
        duration = int(data.get("duration", 30))
    except (TypeError, ValueError):
        duration = 30

    delay = max(0, min(100, delay))
    duration = max(1, min(90, duration))

    otd_impact = round(delay * 0.4, 1)
    stock_risk = round((delay / 100) * (duration / 30) * 3, 1)
    cost_impact = round(delay * duration * 0.8, 0)
    risk_score = min(100, round((delay * 0.5) + (duration * 0.3)))

    severity = "CRITICAL" if risk_score >= 70 else ("ELEVATED" if risk_score >= 40 else "LOW")

    return jsonify(
        {
            "ok": True,
            "delay": delay,
            "duration": duration,
            "otd_impact": otd_impact,
            "stock_risk": stock_risk,
            "cost_impact": cost_impact,
            "risk_score": risk_score,
            "severity": severity,
        }
    )


# ── Dashboard API ─────────────────────────────────────────────────────────────
@app.route("/api/dashboard", methods=["GET"])
@login_required
def api_dashboard():
    return jsonify({"ok": True, **build_dashboard_payload()})


@app.route("/api/kpis", methods=["GET"])
@login_required
def api_kpis():
    dashboard = build_dashboard_payload()
    return jsonify(
        {
            "ok": True,
            "kpis": dashboard["kpis"],
            "trend": dashboard["trend"],
            "supplier_summary": dashboard["supplier_summary"],
            "alerts": dashboard["alerts"],
            "last_updated": dashboard["last_updated"],
            "ai": dashboard["ai"],
        }
    )


# ── Error handlers ────────────────────────────────────────────────────────────
@app.errorhandler(404)
def not_found(_error):
    return jsonify({"ok": False, "error": "Not found"}), 404


@app.errorhandler(500)
def server_error(_error):
    return jsonify({"ok": False, "error": "Internal server error"}), 500


# ── Init ──────────────────────────────────────────────────────────────────────
with app.app_context():
    os.makedirs(os.path.join(BASE_DIR, "instance"), exist_ok=True)

    # If MySQL is unavailable (common during local dev), don't crash the whole app.
    # The /map route will still render but with empty datasets until DB is reachable.
    try:
        db.create_all()

        # Ensure demo user still exists for quick testing (but mark it unverified)
        if User.query.count() == 0:
            demo = User(name="Demo User", email="demo@example.com", is_email_verified=False)
            demo.set_password("demo123")
            db.session.add(demo)
            db.session.commit()

        if Order.query.count() == 0:
            import random

            random.seed(42)
            demo_suppliers = [
                Supplier(name="Acme Logistics", country="Germany", otd=92.0, risk_level="LOW"),
                Supplier(name="Pacific Freight", country="Japan", otd=78.5, risk_level="MEDIUM"),
                Supplier(name="Delta Supply Co", country="Vietnam", otd=65.0, risk_level="HIGH"),
                Supplier(name="Nordic Parts", country="Sweden", otd=88.0, risk_level="LOW"),
            ]
            for supplier in demo_suppliers:
                db.session.add(supplier)
            db.session.flush()

            risks = [10, 20, 15, 25, 30, 40, 35, 45, 50, 60, 55, 70, 65, 75, 80, 85, 80, 90, 85, 90]
            for index, risk in enumerate(risks):
                on_time = random.random() < (risk / 100)
                stockout = random.random() < 0.1
                db.session.add(
                    Order(
                        supplier_id=demo_suppliers[index % len(demo_suppliers)].id,
                        on_time=on_time,
                        stockout=stockout,
                        risk_score=risk,
                    )
                )
            db.session.commit()
    except Exception:
        # Swallow DB init errors so Flask can still boot for route/UI debugging.
        # Once MySQL is reachable, restart to populate demo data.
        pass


# ── Blueprints (mounted routes) ───────────────────────────────────────────────
# (geo map removed)

if __name__ == "__main__":
    # Important: debug=True for dev; disable for production
    app.run(debug=True)
