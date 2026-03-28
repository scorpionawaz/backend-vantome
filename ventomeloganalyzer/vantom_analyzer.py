import os
import json
from google import genai
from google.genai import types

def send_notification(event: str, analysis: str) -> dict:
    """
    Called by Gemini tool call. Returns the notification data
    so it can be sent over the SSE stream to the frontend.
    """
    print(f"[⚡ TOOL EXECUTED] event={event}")
    return {"event": event, "analysis": analysis}


class LogAnalyzer:
    def __init__(self):
        # Initialize client and model
        self.client = genai.Client(api_key=os.environ.get("API_KEY"))
        self.model = "gemini-2.5-flash"
        
        # Define the tool schema
        self.tools = [
            types.Tool(
                function_declarations=[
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
                ]
            ),
        ]
        
        # Configure the model parameters
        self.config = types.GenerateContentConfig(
            tools=self.tools,
            temperature=0.2, # Lower temperature is usually better for log analysis
        )
        
        # 2. Maintain MEMORY by using the Chat service
        self.chat = self.client.chats.create(
            model=self.model,
            config=self.config
        )

    def process_logs(self, logs_batch: str) -> list[dict]:
        """
        Send logs to Gemini. If it calls send_notification, collect those
        notifications and return them so the stream can yield them.
        Returns a list of notification dicts (may be empty if no issues found).
        """
        prompt = f"YOU ARE A CLOUD CONSULTANT and be short and give suggestion in detail. Analyze this batch of logs. If you spot anomalies or important events (e.g. memory exceeded, crashes, high error rates. and remeber if its a analysis and suggestion to user then sent event as 'analysisandsuggestion'), use the send_notification tool with a clear suggestion:\n{logs_batch}"
        
        response = self.chat.send_message(prompt)
        notifications = []
        
        if response.function_calls:
            for function_call in response.function_calls:
                if function_call.name == "send_notification":
                    args = function_call.args
                    event_val = args.get("event", "Unknown Event")
                    analysis_val = args.get("analysis", "No analysis provided")
                    
                    # Collect the notification
                    notif = send_notification(event_val, analysis_val)
                    notifications.append(notif)
                    
                    # Tell Gemini the tool succeeded
                    response = self.chat.send_message(
                        types.Part.from_function_response(
                            name="send_notification",
                            response={"result": "Notification delivered to frontend."}
                        )
                    )
        
        if response.text:
            print(f"[🤖 Gemini]: {response.text[:800]}")
        
        return notifications


if __name__ == "__main__":
    # Initialize our stateful analyzer
    analyzer = LogAnalyzer()
    
    # Simulate processing Batch 1
    batch_1 = "[ERROR] Database connection timeout at 10:04 AM. Retrying in 5s."
    analyzer.process_logs(batch_1)
    
    # Simulate processing Batch 2 (Testing memory - it should remember the previous error)
    batch_2 = "[INFO] Database reconnected successfully at 10:05 AM. All systems nominal."
    analyzer.process_logs(batch_2)