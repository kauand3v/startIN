"""Multimodal foundation (Phase 7.0 — Multimodal Capabilities).

The shared groundwork for the Phase 7 stages (voice, then images, documents
and multimodal workflows), with no user-facing feature of its own:

- :mod:`.formats`: the media formats recognised by their content
  (:class:`MediaFormat`, :class:`Modality`, :func:`detect_format`).
- :mod:`.validation`: size limits while reading, format checks against the
  declared type and extension, duration limits (:class:`MediaLimits`,
  :class:`MediaDescriptor`, :func:`identify`, :func:`read_limited`,
  :func:`check_duration`).
- :mod:`.errors`: one error type per refusal or failure, each with a
  stable code and HTTP status (:class:`MediaError`).
- :mod:`.tempfiles`: private temporary workspaces removed when their
  request ends, and a sweep for leftovers (:class:`TempMediaStore`).
- :mod:`.speech`: the provider-neutral speech-to-text interface and router
  (:class:`SpeechToTextProvider`, :class:`SpeechRouter`).
- :mod:`.providers`: the speech-to-text adapters (OpenAI, Phase 7.1) and
  :func:`build_speech_providers`.
- :mod:`.upload`: bounded ``multipart/form-data`` parsing in memory, with no
  spooling to disk (:func:`read_upload`).
- :mod:`.duration`: the duration read from an audio file's headers
  (:func:`probe_duration`).
- :mod:`.images`: decoding and sanitising uploaded images (Phase 7.2a,
  :func:`sanitize_image`).
- :mod:`.attachments`: sanitised images kept for a limited time
  (:class:`AttachmentService`, table ``attachments``).
- :mod:`.reconciliation`: removes, at every startup and whatever the flags,
  the attachments only deleted conversations used
  (:func:`reconcile_at_startup`).
- :mod:`.maintenance`: while the attachment service is not built, that
  reconciliation and the purge of expired attachments, at startup and every
  hour (:class:`AttachmentMaintenance`).
- :mod:`.screening`: the text in an image is read on this server
  (:mod:`.ocr`: RapidOCR in the process of :mod:`.ocr_worker`), its usual
  reading mistakes undone (:mod:`.ocr_repair`), and checked with the
  Guardian's rules before a model is given the image (:class:`ImageScreener`).
- :mod:`.vision`: images for models (Phase 7.2b): the image processing
  notice (:func:`image_notice`) and the loader of a run's images
  (:class:`AttachmentImages`).
- :mod:`.consent`: versioned processing notices and recorded consent
  (:class:`ProcessingNotice`, :class:`ConsentRegistry`).
- :mod:`.usage`: per-minute usage and cost of media processing
  (:class:`MediaUsageMeter`, table ``media_usage``).
- :mod:`.runtime`: how all of it joins the service lifecycle
  (:class:`MultimodalRuntime`, built when ``MULTIMODAL_ENABLED`` is on).

Media content is never stored in the database, logged or cached. With
``MULTIMODAL_ENABLED`` off (the default) nothing here is built, except the
attachment cleanup of :mod:`.reconciliation` and :mod:`.maintenance`, which
only deletes. The audio
routes of Phase 7.1 (:mod:`app.api.routes.audio`) are mounted only when
``VOICE_ENABLED`` is on too, and the attachment routes of Phase 7.2a
(:mod:`app.api.routes.attachments`) only when ``ATTACHMENTS_ENABLED`` is.
With ``IMAGE_INPUT_ENABLED`` as well, runs may be given attachments, and the
image notice and consent routes (:mod:`app.api.routes.vision`) are mounted.
"""

from .attachments import (
    AttachmentFiles,
    AttachmentNotFoundError,
    AttachmentQuotaError,
    AttachmentRecord,
    AttachmentRegistry,
    AttachmentService,
    PurgeReport,
    purge_attachments,
    record_purge,
)
from .config import MultimodalSettings
from .consent import (
    ConsentRecord,
    ConsentRegistry,
    ConsentStore,
    InMemoryConsentStore,
    ProcessingNotice,
    SQLiteConsentStore,
)
from .errors import (
    ClientDisconnectedError,
    ConsentRequiredError,
    ImageRejectedError,
    MediaBusyError,
    MediaError,
    MediaErrorBody,
    MediaRejectedError,
    MediaTooLargeError,
    MediaUnavailableError,
    ModalityNotAllowedError,
    NoSpeechError,
    NoticeOutdatedError,
    ProviderFailureError,
    ProviderMisconfiguredError,
    ProviderTimeoutError,
    ScreeningUnavailableError,
    TranscriptRejectedError,
    UnsupportedMediaTypeError,
    UploadTimeoutError,
    install_error_handler,
)
from .formats import FORMATS, FORMATS_BY_NAME, MediaFormat, Modality, detect_format, formats_for
from .images import ImageLimits, SanitizedImage, sanitize_image
from .maintenance import AttachmentMaintenance, MaintenanceReport
from .reconciliation import (
    ReconciliationReport,
    attachments_dir_from_env,
    reconcile_at_startup,
    reconcile_deleted_conversations,
)
from .runtime import (
    MediaSlots,
    MultimodalRuntime,
    build_attachment_service,
    build_multimodal_runtime,
)
from .screening import ImageScreener, ImageScreening, build_image_screener
from .speech import SpeechRouter, SpeechToTextProvider, Transcript, TranscriptionRequest
from .tempfiles import TempMediaStore, TempWorkspace
from .usage import (
    InMemoryMediaUsageStore,
    MediaPrice,
    MediaPriceTable,
    MediaUsageMeter,
    MediaUsageRecord,
    MediaUsageTotal,
    SQLiteMediaUsageStore,
)
from .validation import MediaDescriptor, MediaLimits, check_duration, identify, read_limited
from .vision import AttachmentImages, image_notice

__all__ = [
    "AttachmentFiles",
    "AttachmentImages",
    "AttachmentMaintenance",
    "AttachmentNotFoundError",
    "AttachmentQuotaError",
    "AttachmentRecord",
    "AttachmentRegistry",
    "AttachmentService",
    "FORMATS",
    "FORMATS_BY_NAME",
    "ClientDisconnectedError",
    "ConsentRecord",
    "ConsentRegistry",
    "ConsentRequiredError",
    "ConsentStore",
    "ImageLimits",
    "ImageRejectedError",
    "ImageScreener",
    "ImageScreening",
    "InMemoryConsentStore",
    "InMemoryMediaUsageStore",
    "MediaBusyError",
    "MediaDescriptor",
    "MediaError",
    "MediaErrorBody",
    "MediaFormat",
    "MediaLimits",
    "MediaPrice",
    "MediaPriceTable",
    "MediaRejectedError",
    "MediaSlots",
    "MediaTooLargeError",
    "MediaUnavailableError",
    "MediaUsageMeter",
    "MediaUsageRecord",
    "MediaUsageTotal",
    "MaintenanceReport",
    "Modality",
    "ModalityNotAllowedError",
    "MultimodalRuntime",
    "MultimodalSettings",
    "NoSpeechError",
    "NoticeOutdatedError",
    "ProcessingNotice",
    "ProviderFailureError",
    "ProviderMisconfiguredError",
    "ProviderTimeoutError",
    "PurgeReport",
    "ReconciliationReport",
    "SQLiteConsentStore",
    "SanitizedImage",
    "ScreeningUnavailableError",
    "SQLiteMediaUsageStore",
    "SpeechRouter",
    "SpeechToTextProvider",
    "TempMediaStore",
    "TempWorkspace",
    "Transcript",
    "TranscriptRejectedError",
    "TranscriptionRequest",
    "UnsupportedMediaTypeError",
    "UploadTimeoutError",
    "attachments_dir_from_env",
    "build_attachment_service",
    "build_image_screener",
    "build_multimodal_runtime",
    "check_duration",
    "detect_format",
    "formats_for",
    "identify",
    "image_notice",
    "install_error_handler",
    "purge_attachments",
    "read_limited",
    "reconcile_at_startup",
    "reconcile_deleted_conversations",
    "record_purge",
    "sanitize_image",
]
