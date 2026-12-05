from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .modules import MODULE_KEYS, is_admin, user_modules

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    modules = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "full_name", "first_name", "last_name", "phone", "profile_photo",
            "modules", "is_admin",
        ]
        read_only_fields = ["id", "email", "modules", "is_admin"]

    def get_modules(self, obj):
        return user_modules(obj)

    def get_is_admin(self, obj):
        return is_admin(obj)

    def validate_username(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Username cannot be blank.")
        qs = User.objects.filter(username__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This username is already taken.")
        return value


class RegisterSerializer(serializers.ModelSerializer):
    username = serializers.CharField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, validators=[validate_password])
    confirm_password = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "full_name", "email", "phone", "password", "confirm_password"]
        read_only_fields = ["id"]

    def validate_username(self, value):
        value = (value or "").strip()
        if not value:
            return value
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is already taken.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs.pop("confirm_password"):
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        username = (validated_data.get("username") or "").strip()
        if not username:
            validated_data.pop("username", None)
        return User.objects.create_user(password=password, **validated_data)


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, validators=[validate_password])

    def validate_old_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Old password is incorrect.")
        return value

    def save(self):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, validators=[validate_password])


class UserAccessSerializer(serializers.ModelSerializer):
    """Admin view of a user and the modules they can use."""

    modules = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "full_name", "is_active", "date_joined", "last_login", "modules", "is_admin"]
        read_only_fields = fields

    def get_modules(self, obj):
        return user_modules(obj)

    def get_is_admin(self, obj):
        return is_admin(obj)


class ModuleListSerializer(serializers.Serializer):
    modules = serializers.ListField(child=serializers.ChoiceField(choices=MODULE_KEYS), allow_empty=True)


class AdminCreateUserSerializer(serializers.Serializer):
    """Admin adds a person with a starting password and the modules they may use."""

    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8)
    modules = serializers.ListField(child=serializers.ChoiceField(choices=MODULE_KEYS), required=False, default=list)
    is_admin = serializers.BooleanField(required=False, default=False)

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Someone with this email already exists. Give them modules in the list below.")
        return value

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate_is_admin(self, value):
        request = self.context.get("request")
        if value and not (request and request.user.is_superuser):
            raise serializers.ValidationError("Only the superadmin can make another admin.")
        return value

    def create(self, data):
        from .models import UserModuleAccess

        user = User.objects.create_user(
            email=data["email"], password=data["password"], full_name=data.get("full_name", "").strip(),
            is_staff=data.get("is_admin", False),
        )
        UserModuleAccess.objects.bulk_create(
            [UserModuleAccess(user=user, module=m) for m in set(data.get("modules") or [])], ignore_conflicts=True
        )
        return user
