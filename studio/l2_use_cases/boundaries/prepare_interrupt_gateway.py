from abc import ABC, abstractmethod


class PrepareInterruptGateway(ABC):
    """Stops what a prepare started, so a Cancel lands inside a download, not after it.

    A load is one blocking call, and a download inside it can run for an hour. The prepare
    opens a window before its first load and closes it after its last; a stop inside the
    window ends every process the prepare started in it.
    """

    @abstractmethod
    def open(self) -> None:
        """A prepare starts: what starts from now on belongs to it."""

    @abstractmethod
    def interrupt(self) -> None:
        """Stop everything the open prepare started, and anything it starts later."""

    @abstractmethod
    def close(self) -> None:
        """The prepare ended: forget what it started, and lift a stop."""
