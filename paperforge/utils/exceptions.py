"""Custom exception hierarchy for PaperForge AI."""

from __future__ import annotations


class PaperForgeError(Exception):
    """Base exception for all PaperForge AI errors."""


class DocumentAccessError(PaperForgeError):
    """Raised when an input document cannot be opened or read."""


class CorruptedDocumentError(DocumentAccessError):
    """Raised when a .docx or .tex file is malformed or corrupted."""


class PasswordProtectedDocumentError(DocumentAccessError):
    """Raised when a .docx document is encrypted or password-protected."""


class UnsupportedFormatError(PaperForgeError):
    """Raised when an input or output file format is unsupported."""


class ConversionError(PaperForgeError):
    """Raised when conversion between DOCX and LaTeX fails."""


class ExtractionError(PaperForgeError):
    """Raised when extracting content or embedded assets fails."""


class LLMProviderError(PaperForgeError):
    """Raised when an LLM provider call fails or is misconfigured."""


class ConfigurationError(PaperForgeError):
    """Raised when configuration values are invalid or missing."""


class ValidationError(PaperForgeError):
    """Raised when strict document validation fails."""
