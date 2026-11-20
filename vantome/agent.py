import os
import asyncio
import traceback
import base64
import json
from pathlib import Path
from google import genai
from google.genai import types
from .tools import agent_tools, TOOL_FUNCTIONS, set_gcp_context

from dotenv import load_dotenv
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
load_dotenv()

from database import agents_collection

MODEL = os.getenv("GEMINI_LIVE_MODEL", "models/gemini-2.5-flash-native-audio-preview-12-2025")

def get_genai_client():
    api_key = os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Missing API_KEY in environment or .env file.")
    return genai.Client(
        http_options={"api_version": "v1beta"},
        api_key=api_key,
    )

# Nirmal persona is always Live agent 
class Vantome:
    def __init__(self, source: str, agent_id: str):
        self.session = None
        self.output_queue = asyncio.Queue()
        self.source = source if source else "NativeApp"
        self.agent_id = agent_id if agent_id else "no"
        self.ready_event = asyncio.Event()

    async def wait_until_ready(self, timeout: float = 10.0) -> bool:
        """Wait until the Gemini Live session is connected."""
        try:
            await asyncio.wait_for(self.ready_event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

    # fetch the context of the emp'nimi and littel
    

    def _get_session_config(self):
        """Generates dynamic config per user."""
        system_prompt = (
            "Your name is Vantome, a self-healing microservice agent. "
            "When the user asks you to do something, execute the tool directly without asking for permission or which tool to use. "
            "Only ask brief follow-up questions if required inputs are missing. "
            "Send emails when asked. Respond in Hindi/Hinglish or English matching the user."
        )

        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            media_resolution="MEDIA_RESOLUTION_MEDIUM",
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Enceladus")
                ),
            ),
            temperature=0.5,
            context_window_compression=types.ContextWindowCompressionConfig(
                trigger_tokens=25600,
                sliding_window=types.SlidingWindow(target_tokens=12800),
            ),
            tools=agent_tools,
            system_instruction=types.Content(
                parts=[types.Part.from_text(text=system_prompt)],
            ),
            thinking_config=types.ThinkingConfig(
                thinking_level="minimal",
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
        )

    async def send_audio(self, audio_data: bytes):
        """Sends audio bytes from browser to Gemini."""
        if self.session:
            try:
                await self.session.send_realtime_input(audio={"data": audio_data, "mime_type": "audio/pcm"})
            except Exception as e:
                print(f"Error sending audio: {e}")

    async def send_text(self, text: str):
        """Sends text from browser to Gemini."""
        if self.session:
            try:
                await self.session.send_realtime_input(text=text)
            except Exception as e:
                print(f"Error sending text: {e}")

    async def _handle_tool_call(self, tools_called):
        """Executes tools and returns results to Gemini."""
        function_responses = []
        for fc in tools_called.function_calls:
            name = fc.name
            args = fc.args or {}
            fc_id = fc.id

            if name == "end_call":
                print("🔌 Ending Call requested...")
                await self.output_queue.put({"type": "close"})
                function_responses.append(
                    types.FunctionResponse(id=fc_id, name=name, response={"status": "closing"})
                )
                continue

            if name == "device_control":
                print(f"⚡ Device Control Triggered: {args}")
                await self.output_queue.put({"type": "device_signal", "data": args})
                function_responses.append(
                    types.FunctionResponse(id=fc_id, name=name, response={"status": "sent"})
                )
                continue

            if name in TOOL_FUNCTIONS:
                try:
                    result = await asyncio.to_thread(TOOL_FUNCTIONS[name], **args)
                    payload = result if isinstance(result, dict) else {"result": result}
                except Exception as e:
                    print(f"Tool Execution Error ({name}): {e}")
                    payload = {"error": str(e)}
            else:
                print(f"Unknown tool called: {name}")
                payload = {"error": f"Unknown tool: {name}"}

            function_responses.append(
                types.FunctionResponse(id=fc_id, name=name, response=payload)
            )

        if function_responses and self.session:
            await self.session.send_tool_response(function_responses=function_responses)

    async def _load_gcp_context(self):
        """Fetch agent's GCP creds from MongoDB and inject into tools."""
        if self.agent_id == "no":
            print("⚠️ No agent_id, skipping GCP context")
            return
        agent = await agents_collection.find_one({"agentId": self.agent_id})
        if not agent:
            print(f"⚠️ Agent {self.agent_id} not found in DB")
            return
        creds = agent.get("credentialsJson")
        if not creds and agent.get("credentialsRawContent"):
            try:
                creds = json.loads(agent["credentialsRawContent"])
            except Exception:
                pass
        if creds and agent.get("gcpProject") and agent.get("microserviceName"):
            set_gcp_context({
                "cred_dict": creds,
                "project_id": agent["gcpProject"],
                "service_name": agent["microserviceName"],
                "location": agent.get("gcpLocation", "asia-south1"),
                "email": agent.get("email", "")
            })
        else:
            print(f"⚠️ Agent {self.agent_id} missing GCP config")

    async def run(self):
        """Connects to Gemini. This runs until the connection closes."""
        try:
            await self._load_gcp_context()
            config = self._get_session_config()
            client = get_genai_client()

            async with client.aio.live.connect(model=MODEL, config=config) as session:
                self.session = session
                self.ready_event.set()
                print(f"✅ Vantome LiveAgent connected to Gemini Live ({MODEL})")

                while True:
                    async for response in session.receive():
                        # 1. Audio coming back from Gemini
                        if response.data:
                            b64_data = base64.b64encode(response.data).decode("utf-8")
                            await self.output_queue.put({"type": "audio", "data": b64_data})

                        if response.server_content:
                            if response.server_content.interrupted:
                                await self.output_queue.put({"type": "interrupted"})

                            if (
                                response.server_content.output_transcription
                                and response.server_content.output_transcription.text
                            ):
                                await self.output_queue.put({
                                    "type": "text",
                                    "data": response.server_content.output_transcription.text,
                                })

                            if (
                                response.server_content.input_transcription
                                and response.server_content.input_transcription.text
                            ):
                                await self.output_queue.put({
                                    "type": "usertext",
                                    "data": response.server_content.input_transcription.text,
                                })

                        # 2. Direct text / captions coming back
                        if response.text and not (
                            response.server_content and response.server_content.output_transcription
                        ):
                            await self.output_queue.put({"type": "text", "data": response.text})

                        # 3. Tool Calls
                        if response.tool_call:
                            print(f"Tool call received: {response.tool_call}")
                            await self._handle_tool_call(response.tool_call)

        except asyncio.CancelledError:
            print("Agent session cancelled")
        except Exception as e:
            print(f"Error in LiveAgent: {e}")
            traceback.print_exc()
        finally:
            self.session = None
            self.ready_event.clear()