from abc import ABC, abstractmethod

from studio.l1_entities.prompt_profile import PromptGuide, PromptProfile


class PromptProfileGateway(ABC):
    """The prompting guides of the target models, kept apart from any language model."""

    @abstractmethod
    def profiles(self) -> tuple[PromptProfile, ...]: ...

    @abstractmethod
    def profile_for(self, target_model: str) -> PromptProfile | None:
        """The profile whose guide covers `target_model`, or None."""

    @abstractmethod
    def guide(self, profile_id: str, mode: str) -> PromptGuide:
        """Every document the mode needs, loaded and checked. Raise `GuideUnavailable` when a
        document is missing and cannot be fetched."""
