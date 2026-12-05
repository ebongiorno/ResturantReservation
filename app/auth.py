from flask import Blueprint, jsonify, request
from flask_jwt_extended import (
    create_access_token, current_user, get_jwt, jwt_required,
)
from mysql.connector import IntegrityError, errorcode
from werkzeug.security import check_password_hash, generate_password_hash

from app.db import get_db
from app.errors import error


auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def register_auth_handlers(app, jwt):
    @jwt.user_lookup_loader
    def load_user(_header, token):
        with get_db() as db, db.cursor(dictionary=True) as cursor:
            cursor.execute(
                """
                SELECT id, name, email, role FROM users
                WHERE id = %s AND NOT EXISTS (
                    SELECT 1 FROM revoked_tokens WHERE token_id = %s
                )
                """,
                (token["sub"], token["jti"]),
            )
            return cursor.fetchone()

    @jwt.user_lookup_error_loader
    def invalid_session(_header, _token):
        return error("Invalid or logged-out session", 401)


@auth_bp.post("/register")
def register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("Send a JSON object", 400)

    name = data.get("name")
    email = data.get("email")
    password = data.get("password")

    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        return error("Enter a name with 1 to 100 characters", 400)
    if not isinstance(email, str):
        return error("Enter a valid email", 400)
    email = email.strip().lower()
    parts = email.split("@")
    if len(parts) != 2 or not all(parts) or len(email) > 255:
        return error("Enter a valid email", 400)
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        return error("Password must be 8 to 128 characters", 400)

    name = name.strip()
    password_hash = generate_password_hash(password)
    with get_db() as db, db.cursor() as cursor:
        try:
            cursor.execute(
                """
                INSERT INTO users (name, email, password_hash, role)
                VALUES (%s, %s, %s, 'customer')
                """,
                (name, email, password_hash),
            )
            user_id = cursor.lastrowid
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if exc.errno == errorcode.ER_DUP_ENTRY:
                return error("Email already in use", 409)
            raise

    return jsonify(id=user_id, name=name, email=email, role="customer"), 201


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("Send a JSON object", 400)

    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return error("Enter your email and password", 400)
    if not email.strip() or not 1 <= len(password) <= 128:
        return error("Enter your email and password", 400)

    with get_db() as db, db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT id, password_hash, role FROM users WHERE email = %s",
            (email.strip().lower(),),
        )
        user = cursor.fetchone()

    if user is None or not check_password_hash(user["password_hash"], password):
        return error("Invalid email or password", 401)

    token = create_access_token(
        identity=str(user["id"]),
        additional_claims={"role": user["role"]},
    )
    return jsonify(access_token=token), 200


@auth_bp.get("/me")
@jwt_required()
def account():
    return jsonify(dict(current_user)), 200


@auth_bp.post("/logout")
@jwt_required()
def logout():
    token = get_jwt()
    with get_db() as db, db.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO revoked_tokens (token_id, expires_at)
            VALUES (%s, %s) ON DUPLICATE KEY UPDATE token_id = token_id
            """,
            (token["jti"], token["exp"]),
        )
        db.commit()
    return "", 204
