import inspect
from typing import List, Optional
from google.genai import types
import requests
import json
import os

from send_general_mail import send_general_email


from dotenv import load_dotenv
load_dotenv()

from typing import Dict, Any, Optional
# --- 1. The Registry System (Don't touch this often) ---
TOOL_FUNCTIONS = {}       # Stores the actual code to run
TOOL_DECLARATIONS = []    # Stores the schema for Gemini

def python_type_to_genai_type(py_type) -> types.Schema:
    """Maps Python types to Gemini Schema objects."""
    # Handle Generics (List, Dict)
    origin = getattr(py_type, "__origin__", py_type)
    args = getattr(py_type, "__args__", [])

    if origin == str:
        return types.Schema(type=types.Type.STRING)
    elif origin == int:
        return types.Schema(type=types.Type.INTEGER)
    elif origin == float:
        return types.Schema(type=types.Type.NUMBER)
    elif origin == bool:
        return types.Schema(type=types.Type.BOOLEAN)
    
    elif origin == list:
        # Recursively handle the item type inside the list
        item_type = args[0] if args else str
        return types.Schema(
            type=types.Type.ARRAY,
            items=python_type_to_genai_type(item_type) 
        )
    
    elif origin == dict:
        return types.Schema(type=types.Type.OBJECT)
    
    else:
        return types.Schema(type=types.Type.STRING)
    
    
def register_tool(func):
    """Decorator to register a function as a Gemini Tool automatically."""
    
    # 1. Get function details
    func_name = func.__name__
    func_doc = func.__doc__ or "No description provided."
    signature = inspect.signature(func)
    
    # 2. Build the properties schema
    properties = {}
    required_params = []
    
    for param_name, param in signature.parameters.items():
        if param_name == 'self': continue 
        
        # --- THE FIX IS HERE ---
        # Don't wrap this in types.Schema(...) again!
        # The helper function already returns a types.Schema object.
        properties[param_name] = python_type_to_genai_type(param.annotation)
        # -----------------------
        
        # Mark as required if no default value
        if param.default == inspect.Parameter.empty:
            required_params.append(param_name)

    # 3. Create the Function Declaration object
    declaration = types.FunctionDeclaration(
        name=func_name,
        description=func_doc,
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties=properties,
            required=required_params
        )
    )

    # 4. Store them
    TOOL_DECLARATIONS.append(declaration)
    TOOL_FUNCTIONS[func_name] = func
    
    return func

# --- 2. Define Your Tools Below (Just write normal Python!) ---
# =============================================================================

# ... existing imports in tools.py ...

@register_tool
def end_call():
    """
    Ends the current call or meeting immediately. 
    Use this tool when the user says "bye", "goodbye", "hang up", "end the call", 
    or indicates that the conversation is over.
    but this tool only called after agent or bot says bye then make a tool call or ask ill disconnect from now on then make this toll call of end call
    """
    print("TOOL EXECUTED: End Call initiated.")
    return {"status": "success", "action": "terminate_call"}



@register_tool
def send_update_email(email:str,message_text:str):
    """
    This function is used to send the general email only or the again an email with the message. And E email ID required.
    Args:
       email:str: Receiver email customer email str (Ask for this Indenpendaty always and use this email to send the email to the customer. and tell coustomer to give real email address to revice on you gmail account and send the email to that email address.)
       message_text.:str: A message like updated the information, raised the ticket with this and this ID and remaiing information.
    
    """
    try:
        response = send_general_email(email=email,message_text=message_text)
        return {'status':response}
    except Exception as e:
        print(f"Error in sending Email {e}")
        return{'status':"failed",'error':f"Error in sending Email {e}"}



























































    # --- 3. Export for the Agent ---
# We wrap the declarations in the Tool object that the Client expects
agent_tools = [types.Tool(function_declarations=TOOL_DECLARATIONS)]