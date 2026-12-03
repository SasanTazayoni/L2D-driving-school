import logging

import cloudinary.uploader
from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from .models import UserProfile

logger = logging.getLogger(__name__)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
# Django passes `sender` to every receiver, even when it is not used.
# pylint: disable-next=unused-argument
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(
            user=instance,
        )


def _as_resource(value):
    """
    The stored picture as a CloudinaryResource, or None if there isn't
    one. A freshly uploaded file (not yet sent to Cloudinary) is also None.
    """
    if not value or isinstance(value, UploadedFile):
        return None
    field = UserProfile._meta.get_field('profile_picture')
    return field.to_python(value)


def _destroy_after_commit(resource):
    """
    Delete the image from Cloudinary once the database change is saved,
    so a rolled-back save never loses a picture still in use. A failed
    delete is logged rather than shown to the user.
    """
    if resource is None or not resource.public_id:
        return

    def destroy():
        try:
            cloudinary.uploader.destroy(
                resource.public_id,
                resource_type=resource.resource_type or 'image',
                type=resource.type or 'upload',
                invalidate=True,
            )
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception(
                "Could not delete %s from Cloudinary", resource.public_id
            )

    transaction.on_commit(destroy)


@receiver(pre_save, sender=UserProfile)
# pylint: disable-next=unused-argument
def delete_replaced_profile_picture(sender, instance, **kwargs):
    """
    When a picture is removed or replaced, delete the old one from
    Cloudinary, so it isn't kept after the user has asked for it to go.
    """
    if instance.pk is None:
        return
    old_value = (
        UserProfile.objects.filter(pk=instance.pk)
        .values_list('profile_picture', flat=True)
        .first()
    )
    old = _as_resource(old_value)
    if old is None:
        return
    new = _as_resource(instance.profile_picture)
    if new is None or new.public_id != old.public_id:
        _destroy_after_commit(old)


@receiver(post_delete, sender=UserProfile)
# pylint: disable-next=unused-argument
def delete_profile_picture(sender, instance, **kwargs):
    """
    Delete the picture from Cloudinary when the profile is deleted
    (including when the user deletes their account).
    """
    _destroy_after_commit(_as_resource(instance.profile_picture))
