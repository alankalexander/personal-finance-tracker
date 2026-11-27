import calendar
import csv
import io
import os
import smtplib
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage

from dotenv import load_dotenv
from flask import (Flask, Response, abort, flash, redirect, render_template,
                   request, send_from_directory, url_for)
from flask_login import (LoginManager, UserMixin, current_user, login_required,
                         login_user, logout_user)
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFProtect
from flask_wtf.file import FileAllowed, FileField
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from wtforms import (DateField, DecimalField, PasswordField, SelectField,
                     StringField, SubmitField)
from wtforms.validators import (DataRequired, Email, EqualTo, Length,
                                NumberRange, Optional, ValidationError)

load_dotenv()

# ------------------------------------------------------------------
# App setup
# ------------------------------------------------------------------
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
    "DATABASE_URL", "sqlite:///expenses.db").replace("postgres://", "postgresql://")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024            # 5 MB upload limit
app.config["UPLOAD_FOLDER"] = os.path.join(app.instance_path, "receipts")
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

db = SQLAlchemy(app)
migrate = Migrate(app, db)
csrf = CSRFProtect(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

CATEGORIES = ["Food", "Travel", "Bills", "Entertainment", "Groceries", "Health", "Other"]


# ------------------------------------------------------------------
# Models
# ------------------------------------------------------------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    monthly_budget = db.Column(db.Numeric(10, 2), default=0)
    expenses = db.relationship("Expense", backref="user", cascade="all, delete-orphan")

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)


class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    category = db.Column(db.String(30), nullable=False)
    date = db.Column(db.Date, nullable=False, default=date.today)
    receipt = db.Column(db.String(255))                         # <-- moved here
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


class Income(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(100), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    date = db.Column(db.Date, nullable=False, default=date.today)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


class RecurringExpense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    category = db.Column(db.String(30), nullable=False)
    day_of_month = db.Column(db.Integer, nullable=False)
    next_due = db.Column(db.Date, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


class Goal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    target_amount = db.Column(db.Numeric(10, 2), nullable=False)
    saved_amount = db.Column(db.Numeric(10, 2), default=0, nullable=False)
    deadline = db.Column(db.Date)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ------------------------------------------------------------------
# Forms
# ------------------------------------------------------------------
class RegisterForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(3, 50)])
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=6)])
    confirm = PasswordField("Confirm Password", validators=[EqualTo("password")])
    submit = SubmitField("Sign Up")

    def validate_username(self, field):
        if User.query.filter_by(username=field.data).first():
            raise ValidationError("Username already taken.")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.lower()).first():
            raise ValidationError("Email already registered.")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log In")


class ExpenseForm(FlaskForm):                                   # single definition
    title = StringField("Title", validators=[DataRequired(), Length(max=100)])
    amount = DecimalField("Amount", places=2,
                          validators=[DataRequired(), NumberRange(min=0.01)])
    category = SelectField("Category", choices=[(c, c) for c in CATEGORIES])
    date = DateField("Date", default=date.today, validators=[DataRequired()])
    receipt = FileField("Receipt (optional)",
                        validators=[FileAllowed(["jpg", "jpeg", "png", "pdf"],
                                                "Images or PDF only.")])
    submit = SubmitField("Save")


class BudgetForm(FlaskForm):
    monthly_budget = DecimalField("Monthly Budget", places=2,
                                  validators=[DataRequired(), NumberRange(min=0)])


class IncomeForm(FlaskForm):
    source = StringField("Source (e.g. Salary)", validators=[DataRequired(), Length(max=100)])
    amount = DecimalField("Amount", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    date = DateField("Date", default=date.today, validators=[DataRequired()])
    submit = SubmitField("Add Income")


class RecurringForm(FlaskForm):
    title = StringField("Title (e.g. Rent)", validators=[DataRequired(), Length(max=100)])
    amount = DecimalField("Amount", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    category = SelectField("Category", choices=[(c, c) for c in CATEGORIES])
    start_date = DateField("First due date", default=date.today, validators=[DataRequired()])
    submit = SubmitField("Save")


class GoalForm(FlaskForm):
    name = StringField("Goal (e.g. New laptop)", validators=[DataRequired(), Length(max=100)])
    target_amount = DecimalField("Target amount", places=2,
                                 validators=[DataRequired(), NumberRange(min=1)])
    deadline = DateField("Deadline (optional)", validators=[Optional()])
    submit = SubmitField("Create Goal")


class ForgotForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    submit = SubmitField("Send Reset Link")


class ResetForm(FlaskForm):
    password = PasswordField("New Password", validators=[DataRequired(), Length(min=6)])
    confirm = PasswordField("Confirm Password", validators=[EqualTo("password")])
    submit = SubmitField("Reset Password")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def total_spent(expenses):
    return float(sum(e.amount for e in expenses))


def monthly_totals(expenses):
    out = defaultdict(float)
    for e in expenses:
        out[e.date.strftime("%Y-%m")] += float(e.amount)
    return dict(sorted(out.items()))


def category_totals(expenses):
    out = defaultdict(float)
    for e in expenses:
        out[e.category] += float(e.amount)
    return dict(out)


def current_month_total(expenses):
    t = date.today()
    return float(sum(e.amount for e in expenses
                     if (e.date.year, e.date.month) == (t.year, t.month)))


def owned(model, oid):
    """Fetch a row only if it belongs to the logged-in user."""
    obj = db.session.get(model, oid)
    if not obj or obj.user_id != current_user.id:
        abort(404)
    return obj


def own_expense(expense_id):
    return owned(Expense, expense_id)


def add_month(d, day):
    """Same day next month, clamped (the 31st becomes Feb 28)."""
    y, m = d.year + (d.month == 12), d.month % 12 + 1
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def apply_recurring(user):
    """Create expenses for every recurring rule that is due up to today."""
    today, changed = date.today(), False
    rules = RecurringExpense.query.filter_by(user_id=user.id, active=True).all()
    for r in rules:
        while r.next_due <= today:
            db.session.add(Expense(title=r.title, amount=r.amount, category=r.category,
                                   date=r.next_due, user_id=user.id))
            r.next_due = add_month(r.next_due, r.day_of_month)
            changed = True
    if changed:
        db.session.commit()


def save_receipt(file):
    if not file or not getattr(file, "filename", ""):
        return None
    ext = os.path.splitext(secure_filename(file.filename))[1].lower()
    name = f"{uuid.uuid4().hex}{ext}"
    file.save(os.path.join(app.config["UPLOAD_FOLDER"], name))
    return name


def remove_receipt(name):
    if name:
        try:
            os.remove(os.path.join(app.config["UPLOAD_FOLDER"], name))
        except OSError:
            pass


def _serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="pw-reset")


def make_token(user):
    return _serializer().dumps({"id": user.id, "h": user.password_hash[-10:]})


def verify_token(token):
    try:
        data = _serializer().loads(token, max_age=1800)         # 30 minutes
    except BadSignature:
        return None
    user = db.session.get(User, data["id"])
    return user if user and user.password_hash[-10:] == data["h"] else None


def send_reset_email(user):
    link = url_for("reset_password", token=make_token(user), _external=True)
    server = os.getenv("MAIL_SERVER")
    if not server:                       # dev mode: print the link in the terminal
        print(f"\n[DEV] Password reset link for {user.email}:\n{link}\n")
        return
    msg = EmailMessage()
    msg["Subject"] = "Reset your password"
    msg["From"] = os.getenv("MAIL_FROM", os.getenv("MAIL_USERNAME"))
    msg["To"] = user.email
    msg.set_content(f"Open this link to reset your password (valid 30 minutes):\n{link}\n\n"
                    "If you didn't request this, ignore this email.")
    with smtplib.SMTP(server, int(os.getenv("MAIL_PORT", 587))) as s:
        s.starttls()
        s.login(os.getenv("MAIL_USERNAME"), os.getenv("MAIL_PASSWORD"))
        s.send_message(msg)


# ------------------------------------------------------------------
# Auth routes
# ------------------------------------------------------------------
@app.route("/")
def index():
    return redirect(url_for("dashboard" if current_user.is_authenticated else "login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    form = RegisterForm()
    if form.validate_on_submit():
        user = User(username=form.username.data, email=form.email.data.lower())
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Account created. Please log in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.lower()).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            nxt = request.args.get("next")
            return redirect(nxt if nxt and nxt.startswith("/") else url_for("dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html", form=form)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("login"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    form = ForgotForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.lower()).first()
        if user:
            try:
                send_reset_email(user)
            except Exception as exc:
                app.logger.error("Reset email failed: %s", exc)
        flash("If that email is registered, a reset link has been sent.", "info")
        return redirect(url_for("login"))
    return render_template("forgot.html", form=form)


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = verify_token(token)
    if not user:
        flash("That reset link is invalid or has expired.", "danger")
        return redirect(url_for("forgot_password"))
    form = ResetForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        flash("Password updated. Please log in.", "success")
        return redirect(url_for("login"))
    return render_template("reset.html", form=form)


# ------------------------------------------------------------------
# Dashboard + budget
# ------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    apply_recurring(current_user)
    all_expenses = Expense.query.filter_by(user_id=current_user.id).all()
    budget = float(current_user.monthly_budget or 0)
    month = current_month_total(all_expenses)
    return render_template(
        "dashboard.html",
        total=total_spent(all_expenses),
        month=month,
        monthly=monthly_totals(all_expenses),
        by_cat=category_totals(all_expenses),
        budget=budget,
        remaining=budget - month,
        pct=int(month / budget * 100) if budget > 0 else 0,
        over_budget=budget > 0 and month > budget,
    )


@app.route("/expenses")
@login_required
def expense_list():
    apply_recurring(current_user)
    q = Expense.query.filter_by(user_id=current_user.id)

    cat = request.args.get("category")
    start, end = request.args.get("start"), request.args.get("end")
    try:
        if cat:
            q = q.filter_by(category=cat)
        if start:
            q = q.filter(Expense.date >= date.fromisoformat(start))
        if end:
            q = q.filter(Expense.date <= date.fromisoformat(end))
    except ValueError:
        flash("Invalid date filter.", "warning")

    sort_col = Expense.amount if request.args.get("sort") == "amount" else Expense.date
    q = q.order_by(sort_col.asc() if request.args.get("order") == "asc" else sort_col.desc())

    budget = float(current_user.monthly_budget or 0)
    month = current_month_total(Expense.query.filter_by(user_id=current_user.id).all())
    return render_template(
        "expenses.html",
        expenses=q.all(),
        categories=CATEGORIES,
        budget_form=BudgetForm(),
        budget=budget,
        month=month,
        over_budget=budget > 0 and month > budget,
    )
@app.route("/budget", methods=["POST"])
@login_required
def set_budget():
    form = BudgetForm()
    if form.validate_on_submit():
        current_user.monthly_budget = form.monthly_budget.data
        db.session.commit()
        flash("Budget updated.", "success")
    else:
        flash("Enter a valid budget amount.", "warning")
    return redirect(url_for("expense_list"))


# ------------------------------------------------------------------
# Expense CRUD (+ receipts)
# ------------------------------------------------------------------
@app.route("/expense/add", methods=["GET", "POST"])
@login_required
def add_expense():
    form = ExpenseForm()
    if form.validate_on_submit():
        try:
            db.session.add(Expense(
                title=form.title.data, amount=form.amount.data,
                category=form.category.data, date=form.date.data,
                receipt=save_receipt(form.receipt.data),        # <-- added
                user_id=current_user.id))
            db.session.commit()
            flash("Expense added.", "success")
            return redirect(url_for("dashboard"))
        except Exception:
            db.session.rollback()
            flash("Could not save expense.", "danger")
    return render_template("expense_form.html", form=form, heading="Add Expense")


@app.route("/expense/<int:eid>/edit", methods=["GET", "POST"])
@login_required
def edit_expense(eid):
    e = own_expense(eid)
    form = ExpenseForm(obj=e)
    if form.validate_on_submit():
        e.title, e.amount = form.title.data, form.amount.data
        e.category, e.date = form.category.data, form.date.data
        new_file = save_receipt(form.receipt.data)
        if new_file:
            remove_receipt(e.receipt)
            e.receipt = new_file
        db.session.commit()
        flash("Expense updated.", "success")
        return redirect(url_for("dashboard"))
    return render_template("expense_form.html", form=form, heading="Edit Expense")


@app.route("/expense/<int:eid>/delete", methods=["POST"])
@login_required
def delete_expense(eid):
    e = own_expense(eid)
    remove_receipt(e.receipt)
    db.session.delete(e)
    db.session.commit()
    flash("Expense deleted.", "info")
    return redirect(url_for("dashboard"))


@app.route("/receipt/<int:eid>")
@login_required
def receipt(eid):
    e = own_expense(eid)
    if not e.receipt:
        abort(404)
    return send_from_directory(app.config["UPLOAD_FOLDER"], e.receipt)


@app.route("/export.csv")
@login_required
def export_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Title", "Category", "Amount"])
    for e in Expense.query.filter_by(user_id=current_user.id).order_by(Expense.date):
        w.writerow([e.date, e.title, e.category, e.amount])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=expenses.csv"})


# ------------------------------------------------------------------
# Monthly summary
# ------------------------------------------------------------------
@app.route("/summary")
@login_required
def summary():
    apply_recurring(current_user)
    try:
        y, m = map(int, request.args.get("month", date.today().strftime("%Y-%m")).split("-"))
        start = date(y, m, 1)
    except ValueError:
        start = date.today().replace(day=1)
        y, m = start.year, start.month
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    prev = date(y - (m == 1), (m - 2) % 12 + 1, 1)

    exp = (Expense.query.filter(Expense.user_id == current_user.id,
                                Expense.date >= start, Expense.date < nxt)
           .order_by(Expense.amount.desc()).all())
    inc = Income.query.filter(Income.user_id == current_user.id,
                              Income.date >= start, Income.date < nxt).all()
    spent, earned = total_spent(exp), float(sum(i.amount for i in inc))
    return render_template(
        "summary.html", label=start.strftime("%B %Y"), month=start.strftime("%Y-%m"),
        prev_m=prev.strftime("%Y-%m"), next_m=nxt.strftime("%Y-%m"),
        spent=spent, earned=earned, net=earned - spent, count=len(exp),
        cats=sorted(category_totals(exp).items(), key=lambda kv: -kv[1]),
        top=exp[:5], budget=float(current_user.monthly_budget or 0))


# ------------------------------------------------------------------
# Income
# ------------------------------------------------------------------
@app.route("/income", methods=["GET", "POST"])
@login_required
def income():
    form = IncomeForm()
    if form.validate_on_submit():
        db.session.add(Income(source=form.source.data, amount=form.amount.data,
                              date=form.date.data, user_id=current_user.id))
        db.session.commit()
        flash("Income added.", "success")
        return redirect(url_for("income"))
    rows = Income.query.filter_by(user_id=current_user.id).order_by(Income.date.desc()).all()
    return render_template("income.html", form=form, rows=rows,
                           total=float(sum(r.amount for r in rows)))


@app.route("/income/<int:iid>/delete", methods=["POST"])
@login_required
def delete_income(iid):
    db.session.delete(owned(Income, iid))
    db.session.commit()
    flash("Income deleted.", "info")
    return redirect(url_for("income"))


# ------------------------------------------------------------------
# Recurring expenses
# ------------------------------------------------------------------
@app.route("/recurring", methods=["GET", "POST"])
@login_required
def recurring():
    form = RecurringForm()
    if form.validate_on_submit():
        db.session.add(RecurringExpense(
            title=form.title.data, amount=form.amount.data, category=form.category.data,
            day_of_month=form.start_date.data.day, next_due=form.start_date.data,
            user_id=current_user.id))
        db.session.commit()
        apply_recurring(current_user)
        flash("Recurring expense saved.", "success")
        return redirect(url_for("recurring"))
    rows = RecurringExpense.query.filter_by(user_id=current_user.id).all()
    return render_template("recurring.html", form=form, rows=rows)


@app.route("/recurring/<int:rid>/toggle", methods=["POST"])
@login_required
def toggle_recurring(rid):
    r = owned(RecurringExpense, rid)
    r.active = not r.active
    db.session.commit()
    return redirect(url_for("recurring"))


@app.route("/recurring/<int:rid>/delete", methods=["POST"])
@login_required
def delete_recurring(rid):
    db.session.delete(owned(RecurringExpense, rid))
    db.session.commit()
    flash("Recurring expense deleted.", "info")
    return redirect(url_for("recurring"))


# ------------------------------------------------------------------
# Savings goals
# ------------------------------------------------------------------
@app.route("/goals", methods=["GET", "POST"])
@login_required
def goals():
    form = GoalForm()
    if form.validate_on_submit():
        db.session.add(Goal(name=form.name.data, target_amount=form.target_amount.data,
                            deadline=form.deadline.data, user_id=current_user.id))
        db.session.commit()
        flash("Goal created.", "success")
        return redirect(url_for("goals"))
    rows = Goal.query.filter_by(user_id=current_user.id).all()
    return render_template("goals.html", form=form, rows=rows)


@app.route("/goals/<int:gid>/add", methods=["POST"])
@login_required
def goal_contribute(gid):
    g = owned(Goal, gid)
    try:
        amt = Decimal(request.form.get("amount", ""))
        if not amt.is_finite() or amt <= 0:
            raise InvalidOperation
    except InvalidOperation:
        flash("Enter a valid amount.", "warning")
    else:
        g.saved_amount += amt
        db.session.commit()
        flash("Savings added.", "success")
    return redirect(url_for("goals"))


@app.route("/goals/<int:gid>/delete", methods=["POST"])
@login_required
def delete_goal(gid):
    db.session.delete(owned(Goal, gid))
    db.session.commit()
    flash("Goal deleted.", "info")
    return redirect(url_for("goals"))


# ------------------------------------------------------------------
# Error handlers
# ------------------------------------------------------------------
@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, msg="Page not found"), 404


@app.errorhandler(413)
def too_large(e):
    flash("File too large (max 5 MB).", "danger")
    return redirect(url_for("dashboard"))


@app.errorhandler(500)
def server_error(e):
    db.session.rollback()
    return render_template("error.html", code=500, msg="Something went wrong"), 500


# ------------------------------------------------------------------
# Run (must stay at the very bottom)
# ------------------------------------------------------------------
with app.app_context():
    db.create_all()

if __name__ == "__main__":
    app.run(debug=True)