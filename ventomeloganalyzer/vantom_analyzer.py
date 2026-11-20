import os
import json
from google import genai
from google.genai import types
from operations.resources import get_container_resources, update_container_resources
from operations.rollback import rollback_to_previous_revision
from send_general_mail import send_general_email


def send_notification(event: str, analysis: str) -> dict:
    """
    Called by Gemini tool call. Returns the notification data
    so it can be sent over the SSE stream to the frontend.
    """
    print(f"[⚡ TOOL EXECUTED] event={event}")
    return {"event": event, "analysis": analysis}


class LogAnalyzer:
    def __init__(self, cred_dict: dict, project_id: str, service_name: str, location: str = "asia-south1", email: str = ""):
        """
        Initialize with GCP context. Gemini never sees credentials —
        the wrapper functions fill them in automatically.
        """
        self.cred_dict = cred_dict
        self.project_id = project_id
        self.service_name = service_name
        self.location = location
        self.email = email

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
                    # Tool 4: Rollback to previous revision
                    types.FunctionDeclaration(
                        name="rollback_service",
                        description="Rolls back the Cloud Run service to the previous stable revision by shifting 100% of traffic to it. Use this when the current deployment is crashing or unhealthy and needs an immediate rollback. No parameters needed.",
                        parameters=genai.types.Schema(
                            type=genai.types.Type.OBJECT,
                            properties={},
                        ),
                    ),
                ]
            ),
        ]
        
        # Configure the model parameters
        self.config = types.GenerateContentConfig(
            tools=self.tools,
            temperature=0.2,
            http_options=types.HttpOptions(api_version="v1beta"),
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
            # Also send email notification
            self._send_email_notification(event_val, analysis_val)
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
                self._send_email_notification("resource_update", result)
                return notif, result
            except Exception as e:
                return None, f"Error updating resources: {str(e)}"

        elif name == "rollback_service":
            # Gemini passes NO params — we fill in everything
            try:
                result = rollback_to_previous_revision(
                    self.cred_dict, self.project_id, self.service_name, self.location
                )
                notif = send_notification(
                    "rollback",
                    f"Rollback initiated: {result}"
                )
                self._send_email_notification("rollback", result)
                return notif, result
            except Exception as e:
                return None, f"Error during rollback: {str(e)}"

        return None, f"Unknown tool: {name}"

    def _send_email_notification(self, event: str, analysis: str):
        """Fire off an email with the same data that goes to the frontend notification."""
        if not self.email or "@" not in self.email:
            print("[Analyzer] No email configured, skipping email notification.")
            return
        try:
            send_general_email(
                email=self.email,
                project_name=self.project_id,
                microservice_name=self.service_name,
                updates=f"[{event}] {analysis}"
            )
            print(f"[Analyzer] Email sent to {self.email}")
        except Exception as e:
            print(f"[Analyzer] Email failed: {e}")

    def process_logs(self, logs_batch: str) -> list[dict]:
        """
        Send logs to Gemini. It may call tools (send_notification, get/update resources).
        Handles multi-turn tool calls (Gemini may chain: get_resources → update_resources → notify).
        Returns a list of notification dicts to be sent over the SSE stream.
        """
        prompt = f"""
YOU ARE A CLOUD CONSULTANT. Be short and give suggestions in detail.

Analyze this batch of logs and surface important events (memory exceeded, crashes, high error rates, etc.).

Rules:
1. For analysis/suggestions to the user, call send_notification with event='analysisandsuggestion'.
2. If limits appear exceeded, you may call update_container_resources.
3. After updating resources, notify the user with send_notification using event='resource_update' and include updated CPU/Memory.
4. If the service is repeatedly crashing or unhealthy, use rollback_service to roll back to the previous stable revision.
5. For scaling/rollback style operational updates, use event='resource_update for every update whethere rollback or anything event will be event='resource_update '.
6. if you saw in runtime errors like zero divison and all then please roll back to previous stable revision as given in tool call.
7. remeber you can just take actions cannot ask for user apporval beacause , you are not a bot. take actions or give suggestions. and perform actions as
Logs batch:
{logs_batch}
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
