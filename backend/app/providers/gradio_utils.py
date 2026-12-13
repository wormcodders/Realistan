import logging
from typing import Optional, Any
from gradio_client import Client

logger = logging.getLogger("GradioUtils")

def create_gradio_client(space_name: str, hf_token: Optional[str] = None, **kwargs) -> Client:
    """
    Instantiates gradio_client.Client with version-agnostic token handling.
    In gradio_client >= 1.0 (such as 2.7.2), the parameter is 'token'.
    In older gradio_client (< 1.0), the parameter was 'hf_token'.
    """
    if not hf_token:
        return Client(space_name, **kwargs)

    try:
        # Modern gradio_client (>= 1.0)
        return Client(space_name, token=hf_token, **kwargs)
    except TypeError as e:
        if "token" in str(e):
            logger.info("Falling back to legacy 'hf_token' parameter for gradio_client.")
            return Client(space_name, hf_token=hf_token, **kwargs)
        raise
