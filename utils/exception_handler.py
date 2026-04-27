import logging
from typing import Dict, Any, Optional, Union
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError, ClientAuthenticationError
import json

logger = logging.getLogger(__name__)

class FileQAException(Exception):
    """Base exception class for FileQA application."""
    def __init__(self, message: str, error_type: str = "GENERAL_ERROR", status_code: int = 500, details: Optional[Dict] = None):
        super().__init__(message)
        self.message = message
        self.error_type = error_type
        self.status_code = status_code
        self.details = details or {}

class ValidationError(FileQAException):
    """Exception for validation errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "VALIDATION_ERROR", 400, details)

class AuthenticationError(FileQAException):
    """Exception for authentication errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "AUTHENTICATION_ERROR", 401, details)

class AuthorizationError(FileQAException):
    """Exception for authorization errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "AUTHORIZATION_ERROR", 403, details)

class ResourceNotFoundError(FileQAException):
    """Exception for resource not found errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "RESOURCE_NOT_FOUND", 404, details)

class FileProcessingError(FileQAException):
    """Exception for file processing errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "FILE_PROCESSING_ERROR", 422, details)

class StorageError(FileQAException):
    """Exception for storage-related errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "STORAGE_ERROR", 503, details)

class LLMError(FileQAException):
    """Exception for LLM-related errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "LLM_ERROR", 503, details)

class SessionError(FileQAException):
    """Exception for session-related errors."""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "SESSION_ERROR", 400, details)

def handle_exception(exception: Exception, context: str = "Unknown") -> Dict[str, Any]:
    """
    Centralized exception handler that converts any exception to a standardized response format.
    
    Args:
        exception: The exception that was raised
        context: Context information about where the exception occurred
        
    Returns:
        Dictionary containing error information with status code, error type, and user-friendly message
    """
    logger.error(f"Exception in {context}: {str(exception)}")
    logger.error(f"Exception type: {type(exception).__name__}")
    
    # If it's already a FileQAException, use its properties
    if isinstance(exception, FileQAException):
        return {
            "error": exception.message,
            "error_type": exception.error_type,
            "status_code": exception.status_code,
            "details": exception.details,
            "status": "error"
        }
    
    # Handle Azure-specific exceptions
    if isinstance(exception, ClientAuthenticationError):
        return {
            "error": "Authentication failed. Please check your credentials.",
            "error_type": "AUTHENTICATION_ERROR",
            "status_code": 401,
            "details": {"azure_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, ResourceNotFoundError):
        return {
            "error": "The requested resource was not found.",
            "error_type": "RESOURCE_NOT_FOUND",
            "status_code": 404,
            "details": {"azure_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, ResourceExistsError):
        return {
            "error": "The resource already exists.",
            "error_type": "RESOURCE_EXISTS_ERROR",
            "status_code": 409,
            "details": {"azure_error": str(exception)},
            "status": "error"
        }
    
    # Handle common Python exceptions
    if isinstance(exception, ValueError):
        return {
            "error": f"Invalid value provided: {str(exception)}",
            "error_type": "VALIDATION_ERROR",
            "status_code": 400,
            "details": {"validation_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, FileNotFoundError):
        return {
            "error": f"File not found: {str(exception)}",
            "error_type": "FILE_NOT_FOUND",
            "status_code": 404,
            "details": {"file_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, PermissionError):
        return {
            "error": "Permission denied. You don't have access to this resource.",
            "error_type": "PERMISSION_ERROR",
            "status_code": 403,
            "details": {"permission_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, json.JSONDecodeError):
        return {
            "error": "Invalid JSON format provided.",
            "error_type": "JSON_ERROR",
            "status_code": 400,
            "details": {"json_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, OSError):
        return {
            "error": "System error occurred while processing your request.",
            "error_type": "SYSTEM_ERROR",
            "status_code": 500,
            "details": {"system_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, MemoryError):
        return {
            "error": "System is running low on memory. Please try again later.",
            "error_type": "MEMORY_ERROR",
            "status_code": 503,
            "details": {"memory_error": str(exception)},
            "status": "error"
        }
    
    if isinstance(exception, TimeoutError):
        return {
            "error": "Request timed out. Please try again.",
            "error_type": "TIMEOUT_ERROR",
            "status_code": 408,
            "details": {"timeout_error": str(exception)},
            "status": "error"
        }
    
    # Handle connection-related errors
    if "connection" in str(exception).lower() or "network" in str(exception).lower():
        return {
            "error": "Network connection error. Please check your internet connection and try again.",
            "error_type": "NETWORK_ERROR",
            "status_code": 503,
            "details": {"network_error": str(exception)},
            "status": "error"
        }
    
    # Default case for unknown exceptions
    return {
        "error": "An unexpected error occurred. Please try again or contact support if the issue persists.",
        "error_type": "UNKNOWN_ERROR",
        "status_code": 500,
        "details": {"unknown_error": str(exception)},
        "status": "error"
    }

def create_error_response(exception: Exception, context: str = "Unknown") -> Dict[str, Any]:
    """
    Create a standardized error response for HTTP responses.
    
    Args:
        exception: The exception that was raised
        context: Context information about where the exception occurred
        
    Returns:
        Dictionary containing the error response
    """
    error_info = handle_exception(exception, context)
    
    return error_info

def validate_required_fields(data: Dict[str, Any], required_fields: list, context: str = "Validation") -> None:
    """
    Validate that required fields are present in the data.
    
    Args:
        data: Dictionary containing the data to validate
        required_fields: List of required field names
        context: Context for error messages
        
    Raises:
        ValidationError: If any required field is missing
    """
    missing_fields = []
    for field in required_fields:
        if field not in data or data[field] is None or (isinstance(data[field], str) and not data[field].strip()):
            missing_fields.append(field)
    
    if missing_fields:
        raise ValidationError(
            f"Missing required fields: {', '.join(missing_fields)}",
            {"missing_fields": missing_fields}
        )

def validate_file_type(filename: str, allowed_extensions: list) -> None:
    """
    Validate that a file has an allowed extension.
    
    Args:
        filename: Name of the file to validate
        allowed_extensions: List of allowed file extensions (with or without dot)
        
    Raises:
        FileProcessingError: If file type is not allowed
    """
    import os
    file_ext = os.path.splitext(filename)[1].lower()
    
    # Normalize extensions to include dot
    normalized_allowed = [ext if ext.startswith('.') else f'.{ext}' for ext in allowed_extensions]
    
    if file_ext not in normalized_allowed:
        raise FileProcessingError(
            f"File type '{file_ext}' is not supported. Allowed types: {', '.join(allowed_extensions)}",
            {"file_extension": file_ext, "allowed_extensions": allowed_extensions}
        )

def validate_session_id(session_id: str) -> None:
    """
    Validate that a session ID is properly formatted.
    
    Args:
        session_id: Session ID to validate
        
    Raises:
        SessionError: If session ID is invalid
    """
    if not session_id or not isinstance(session_id, str):
        raise SessionError("Session ID is required and must be a string")
    
    if len(session_id.strip()) == 0:
        raise SessionError("Session ID cannot be empty")
    
    # Basic UUID validation (if session_id is expected to be a UUID)
    if len(session_id) == 36:  # UUID length
        import re
        uuid_pattern = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.IGNORECASE)
        if not uuid_pattern.match(session_id):
            raise SessionError("Invalid session ID format")

def validate_file_size(file_content: bytes, max_size: int = None) -> None:
    """
    Validate that a file is within the allowed size limit.
    
    Args:
        file_content: File content as bytes
        max_size: Maximum allowed file size in bytes
        
    Raises:
        FileProcessingError: If file is too large
    """
    from config import MAX_FILE_SIZE
    max_size = max_size or MAX_FILE_SIZE
    
    if len(file_content) > max_size:
        size_mb = len(file_content) / (1024 * 1024)
        max_size_mb = max_size / (1024 * 1024)
        raise FileProcessingError(
            f"File size ({size_mb:.2f}MB) exceeds maximum allowed size ({max_size_mb:.2f}MB)",
            {"file_size": len(file_content), "max_size": max_size}
        ) 