import os
import json
from google import genai
from google.genai import types
from operations.resources import get_container_resources, update_container_resources


def send_notification(event: str, analysis: str) -> dict:
    """
    Called by Gemini tool call. Returns the notification data
    so it can be sent over the SSE stream to the frontend.
    """
    print(f"[⚡ TOOL EXECUTED] event={event}")
    return {"event": event, "analysis": analysis}


class LogAnalyzer:
    def __init__(self, cred_dict: dict, project_id: str, service_name: str, location: str = "asia-south1"):
        """
        Initialize with GCP context. Gemini never sees credentials —
        the wrapper functions fill them in automatically.
        """
        self.cred_dict = cred_dict
        self.project_id = project_id
        self.service_name = service_name
        self.location = location

        # Initialize client and model
        self.client = genai.Client(api_key=os.environ.get("API_KEY"))
        self.model = "gemini-2.5-flash-lite"
        
        # Define all tools Gemini can use
        self.tools = [
            types.Tool(
                function_declarations=[
                    # Tool 1: Send notification to frontend
                    types.FunctionDeclaration(
                        name="send_notification",
                        description="Sends the notification to the front end. Gets triggered for events, analysis, suggestions, or actions.",
                        parameters=genai.types.Schema(
                            type=genai.types.Type.OBJECT,
                            required=["event", "analysis"],
                            properties={
                                "event": genai.types.Schema(type=genai.types.Type.STRING),
                                "analysis": genai.types.Schema(type=genai.types.Type.STRING),
                            },
                        ),
                    ),
                    # Tool 2: Get current CPU & Memory of the service
                    types.FunctionDeclaration(
                        name="get_container_resources",
                        description="Fetches the current CPU and Memory limits allocated to the Cloud Run container. Use this to check what resources are currently assigned before suggesting changes.",
                        parameters=genai.types.Schema(
                            type=genai.types.Type.OBJECT,
                            properties={},
                        ),
                    ),
                    # Tool 3: Update CPU & Memory of the service
                    types.FunctionDeclaration(
                        name="update_container_resources",
                        description="Updates the CPU and Memory limits of the Cloud Run container and triggers a new deployment. Only use this when the user/system needs to scale resources.",
                        parameters=genai.types.Schema(
                            type=genai.types.Type.OBJECT,
                            required=["cpu_limit", "memory_limit"],
                            properties={
                                "cpu_limit": genai.types.Schema(
                                    type=genai.types.Type.STRING,
                                    description="CPU limit. Examples: '1', '2', '4'"
                                ),
                                "memory_limit": genai.types.Schema(
                                    type=genai.types.Type.STRING,
                                    description="Memory limit. Examples: '256Mi', '512Mi', '1Gi', '2Gi'"
                                ),
                            },
                        ),
                    ),
                ]
            ),
        ]
        
        # Configure the model parameters
        self.config = types.GenerateContentConfig(
            tools=self.tools,
            temperature=0.2,
        )
        
        # Maintain MEMORY by using the Chat service
        self.chat = self.client.chats.create(
            model=self.model,
            config=self.config
        )

    def _execute_tool(self, function_call) -> tuple[dict | None, str]:
        """
        Execute a tool call. Returns (notification_or_None, result_string).
        Credentials/project/service are filled in automatically — Gemini never sees them.
        """
        name = function_call.name
        args = function_call.args

        if name == "send_notification":
            event_val = args.get("event", "Unknown Event")
            analysis_val = args.get("analysis", "No analysis provided")
            notif = send_notification(event_val, analysis_val)
            return notif, "Notification delivered to frontend."

        elif name == "get_container_resources":
            # Gemini passes NO params — we fill in creds/project/service
            try:
                result = get_container_resources(
                    self.cred_dict, self.project_id, self.service_name, self.location
                )
                return None, json.dumps(result)
            except Exception as e:
                return None, f"Error fetching resources: {str(e)}"

        elif name == "update_container_resources":
            # Gemini only passes cpu_limit and memory_limit
            cpu = args.get("cpu_limit", "1")
            memory = args.get("memory_limit", "512Mi")
            try:
                result = update_container_resources(
                    self.cred_dict, self.project_id, self.service_name, cpu, memory, self.location
                )
                # Also send a notification about the update
                notif = send_notification(
                    "resource_update",
                    f"Resources updated: {cpu} CPU, {memory} RAM. A new revision is deploying."
                )
                return notif, result
            except Exception as e:
                return None, f"Error updating resources: {str(e)}"

        return None, f"Unknown tool: {name}"

    def process_logs(self, logs_batch: str) -> list[dict]:
        """
        Send logs to Gemini. It may call tools (send_notification, get/update resources).
        Handles multi-turn tool calls (Gemini may chain: get_resources → update_resources → notify).
        Returns a list of notification dicts to be sent over the SSE stream.
        """
        prompt = f"""YOU ARE A CLOUD CONSULTANT and be short and crisp. Analyze this batch of logs. If you spot anomalies or important events (e.g. memory exceeded, crashes, high error rates, 
        and remember if its a analysis and suggestion to user then sent event as 'analysisandsuggestion'), use the send_notification tool with a clear suggestion. 
        You can also check current resources with get_container_resources or update them with update_container_resources if needed:\n{logs_batch}
        
        and if you got to know that the limit is exceeded and you succussfylly notified then you can update the resources with update_container_resources tool and ater suggesting you should must fire thiis and also tell user that resource has been updated to cpu and memory and later sent event as: event=resource_update with proper details (For horizontal scaling vertical sacling , rollbak youll use event=resource_update only). 
        """
        response = self.chat.send_message(prompt)
        notifications = []
        
        # Handle multi-turn tool calls (Gemini may call multiple tools in sequence)
        while response.function_calls:
            for function_call in response.function_calls:
                print(f"[🔧 Tool Call] {function_call.name}({function_call.args})")
                
                notif, result_str = self._execute_tool(function_call)
                if notif:
                    notifications.append(notif)
                
                # Send tool result back to Gemini so it can continue
                response = self.chat.send_message(
                    types.Part.from_function_response(
                        name=function_call.name,
                        response={"result": result_str}
                    )
                )
        
        if response.text:
            print(f"[🤖 Gemini]: {response.text[:800]}")
        
        return notifications
