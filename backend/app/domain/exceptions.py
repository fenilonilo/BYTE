from __future__ import annotations


class DomainError(Exception):
    """Base for all domain errors."""


class RegistryError(DomainError):
    """Base for registry errors."""


class RegistryDuplicateError(RegistryError):
    """Raised when registering a key that already exists."""


class RegistryKeyError(RegistryError):
    """Raised when looking up a key that does not exist."""


class AgentError(DomainError):
    """Raised when an agent fails to produce a reply."""


class ClimateError(DomainError):
    """Raised when an air-conditioner operation is invalid or fails."""


class UnknownClimateDeviceError(ClimateError):
    """Raised when a climate device name is not in the configured list."""


class LightError(DomainError):
    """Raised when a light operation is invalid or fails."""


class UnknownLightDeviceError(LightError):
    """Raised when a light name is not in the configured list."""


class MusicError(DomainError):
    """Raised when a music operation is invalid or fails."""


class UnknownMusicDeviceError(MusicError):
    """Raised when a playback device name is not available."""


class MusicOfflineError(MusicError):
    """Raised when no playback device is reachable (offline, closed app, none active)."""


class GuardError(DomainError):
    """Raised when a safety rule refuses a tool call (unknown uri)."""


class UnknownUriError(GuardError, MusicError):
    """Raised when the model asks to play a uri no search or playlist returned."""


class LiveSessionError(DomainError):
    """Raised when a live (voice) session cannot be opened or breaks."""


class StateError(DomainError):
    """A small persisted value could not be read or written."""


class ConfigError(DomainError):
    """Raised at boot when settings are invalid."""


class ToolArgumentError(DomainError):
    """Raised when the model passes missing or mistyped tool arguments."""


class EventNotFoundError(DomainError):
    """Raised when a calendar event id does not exist."""


class CalendarError(DomainError):
    """Raised when the calendar service fails or refuses a request."""


class FinanceError(DomainError):
    """Raised when FinFlow fails, is unreachable or refuses a request."""


class ListError(DomainError):
    """Raised when a task list service fails or a list or item does not exist."""


class ReminderNotFoundError(DomainError):
    """Raised when a reminder id does not exist."""


class ActionNotFoundError(DomainError):
    """Raised when a scheduled action id does not exist."""


class MemoryNotFoundError(DomainError):
    """Raised when a memory fact id does not exist."""


class SceneError(DomainError):
    """Raised when a scene is invalid or does not exist."""


class SpeechError(DomainError):
    """Raised when text-to-speech fails."""


class PushError(DomainError):
    """Raised when a phone notification was not delivered."""


class KnowledgeError(DomainError):
    """Raised when the knowledge store, the embedder or a document source fails."""


class RoutineSourceError(DomainError):
    """Raised when the routine source (Notion) is unreachable or answers something unreadable."""


class ProjectError(DomainError):
    """Raised when a project terminal cannot be started or driven."""


class UnknownProjectError(ProjectError):
    """Raised when a project name is not in the configured list."""


class ProjectNotTrustedError(ProjectError):
    """Raised when Claude Code has not trusted the project folder yet (its dialog would block)."""


class LynusBusyError(ProjectError):
    """Raised when Lynus is asked for something its current phase does not allow."""


class WeatherError(DomainError):
    """Raised when a weather lookup fails."""


class UnknownPlaceError(WeatherError):
    """Raised when no city matches the name the model gave."""


class WeatherUnavailableError(WeatherError):
    """Raised when the weather service fails or returns something unreadable."""


class HolidayError(DomainError):
    """Raised when the holiday source fails or returns something unreadable."""


class HealthError(DomainError):
    """Raised when the exam source fails or has no such exam."""


class UnknownExamError(HealthError):
    """Raised when the name matches no analyte, or several; the message says which."""


class HealthUnavailableError(HealthError):
    """Raised when the exam service fails or returns something unreadable."""


def failure_reason(exc: BaseException) -> str:
    """Short, content-free category for logs: guard, offline, validation or upstream."""
    # ponytail: domain validators raise plain LightError/MusicError, so those read as upstream
    if isinstance(exc, GuardError):
        return "guard"
    if isinstance(exc, MusicOfflineError):
        return "offline"
    if isinstance(
        exc,
        ToolArgumentError
        | RegistryKeyError
        | EventNotFoundError
        | ReminderNotFoundError
        | ListError
        | ActionNotFoundError
        | MemoryNotFoundError
        | SceneError
        | UnknownLightDeviceError
        | UnknownClimateDeviceError
        | UnknownMusicDeviceError
        | UnknownProjectError
        | UnknownExamError,
    ):
        return "validation"
    return "upstream"


class PlanError(DomainError):
    """Raised when a day-by-day plan file is missing, unreadable or not writable."""


class HostStatusUnavailableError(DomainError):
    """Raised when the host status snapshot is missing or unreadable."""


class ModelUnavailableError(DomainError):
    """Raised when chat or live has no usable model (missing key); the rest keeps working."""


class DocumentError(DomainError):
    """Raised when the documents folder is missing, unreadable or not writable."""


class DocumentNotFoundError(DocumentError):
    """Raised when a document id is invalid, unknown or has no such file yet."""


class DocumentBusyError(DocumentError):
    """Raised when a document is being written and cannot be deleted."""


class UnknownCameraError(DomainError):
    """Raised when a camera name is not in the configured list."""


class CameraUnavailableError(DomainError):
    """Raised when a camera is off, unreachable or returns no usable frame."""


class LiveVideoUnavailableError(DomainError):
    """Raised when the live video relay (go2rtc) is down or refuses the stream."""


class MuseError(DomainError):
    """Raised when the Muse task queue is unavailable."""


class NothingToConfirmError(DomainError):
    """Raised instead of asking when there is nothing to do; its message is the answer."""


class ParcelStoreError(DomainError):
    """The parcel list could not be read or written."""


class ParcelNotFoundError(ParcelStoreError):
    """No parcel with that id."""


class ParcelSourceError(DomainError):
    """A parcel source could not be read."""


class ParcelLoginError(ParcelSourceError):
    """A tracking page that asks to sign in."""


class UnsafeUrlError(DomainError):
    """A link that must not be opened. Not a ParcelSourceError: it is refused, never listed."""


class ParcelTooSoonError(DomainError):
    """The owner asked for another refresh too soon."""


class DiaryError(DomainError):
    """The diary could not be read or written."""


class DiaryNotFoundError(DiaryError):
    """Raised when a diary entry id does not exist."""
