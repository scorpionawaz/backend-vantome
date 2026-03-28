import os
import asyncio
import traceback
import base64
import json
from google import genai
from google.genai import types
# Import the auto-generated tools
from .tools import agent_tools, TOOL_FUNCTIONS
import os

from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# 1. Robust API Key Check
# Try "LIVEAPI" first, then "api_key", then your hardcoded fallback
API_KEY = os.getenv("API_KEY")

MODEL = "models/gemini-2.5-flash-native-audio-preview-12-2025"

client = genai.Client(
    # http_options={"api_version": "v1beta"},
    api_key=API_KEY,
)

# Nirmal persona is always Live agent 
class Vantome:
    def __init__(self,source:str,agent_id:str):
        self.session = None
        self.output_queue = asyncio.Queue()
        self.source = source if source else "NativeApp"
        self.agent_id = agent_id if agent_id else "no"

    # fetch the context of the emp'nimi and littel
    

    def _get_session_config(self):
        """Generates dynamic config per user."""
        system_prompt = (            """
        
        Your Name is Vantome, an self-Healing Microsevrvice Agent.
        
        
        """ )
    
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            media_resolution="MEDIA_RESOLUTION_MEDIUM",
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Enceladus")
                ),
                language_code="hi-IN",
                
            ),
            temperature=0.5,
            context_window_compression=types.ContextWindowCompressionConfig(
                trigger_tokens=25600,
                sliding_window=types.SlidingWindow(target_tokens=12800),
            ),
            tools=agent_tools,
            system_instruction=types.Content(
                parts=[types.Part.from_text(text=system_prompt)],
                role="user"
            ),
            thinking_config=types.ThinkingConfig(
                thinking_budget=0,
                thinking_level=types.ThinkingLevel.MINIMAL
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
                                  # realtime_input_config=types.RealtimeInputConfig(
            #     automatic_activity_detection=types.AutomaticActivityDetection(
            #         # start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
            #         # end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW
            #     )
                                             
            # )
        )

    async def send_audio(self, audio_data: bytes):
        """Sends audio bytes from browser to Gemini."""
        if self.session:
            await self.session.send_realtime_input(audio={"data": audio_data, "mime_type": "audio/pcm"})

    async def send_text(self, text: str):
        """Sends text from browser to Gemini."""
        if self.session:
            await self.session.send_realtime_input(text=text)

    async def _handle_tool_call(self, tools_called):
        """Executes tools and returns result to Gemini."""
        function_responses = []
        for fc in tools_called.function_calls:
            name = fc.name
            args = fc.args
            id = fc.id

            # part of ending the call if escalated
            if name == "end_call":
                # THIS IS THE NEW PART
                print("🔌 Ending Call requested...")
                await self.output_queue.put({"type": "close"})
            
            if name == "device_control":
                print(f"⚡ Device Control Triggered: {args}")
                # Send the specific payload to the frontend via WebSocket
                await self.output_queue.put({
                    "type": "device_signal", 
                    "data": args
                })


            if name in TOOL_FUNCTIONS:
                try:
                    # Execute tool
                    result = TOOL_FUNCTIONS[name](**args)
                    function_response=types.FunctionResponse(
                        id=id,
                        response=result,
                        name=name
                    )
                    function_responses.append(function_response)
        
                except Exception as e:
                    print(f"Tool Execution Error: {e}")
            else:
                print(f"Unknown tool called: {name}")
        await self.session.send_tool_response(function_responses=function_responses)

    async def run(self):
        """Connects to Gemini with retry logic. This runs until the connection closes."""
        config = self._get_session_config()
        max_retries = 3
        base_delay = 2  # seconds

        for attempt in range(1, max_retries + 1):
            try:
                print(f"🔌 Gemini Live connect attempt {attempt}/{max_retries} ...")
                async with client.aio.live.connect(
                    model=MODEL,
                    config=config,
                ) as session:
                    self.session = session
                    print(f"✅ Gemini Live connected on attempt {attempt}")

                    while True:
                        async for response in session.receive():
                            # 1. Audio coming back from Gemini
                            if response.data:
                                b64_data = base64.b64encode(response.data).decode("utf-8")
                                await self.output_queue.put({"type": "audio", "data": b64_data})

                            if response.server_content:
                                if response.server_content.output_transcription and response.server_content.output_transcription.text:
                                    await self.output_queue.put({"type": "text", "data": response.server_content.output_transcription.text})

                                if response.server_content.input_transcription and response.server_content.input_transcription.text:
                                    await self.output_queue.put({"type": "usertext", "data": response.server_content.input_transcription.text})
                            # 2. Text/Captions coming back
                            if response.text:
                                print(f"Models Text Response for: {response.text}")
                                await self.output_queue.put({"type": "text", "data": response.text})

                            # 3. Tool Calls (Gemini wants to raise hand, etc.)
                            if response.tool_call:
                                print(f"Tool call received for EmpID: {response.tool_call}")
                                await self._handle_tool_call(response.tool_call)
                    # If we reach here, session ended normally — no retry needed
                    return

            except asyncio.CancelledError:
                print(f"Agent session cancelled")
                return  # Don't retry on intentional cancellation
            except TimeoutError as e:
                print(f"⏱️ Gemini connect timed out (attempt {attempt}/{max_retries}): {e}")
                if attempt < max_retries:
                    delay = base_delay * (2 ** (attempt - 1))
                    print(f"   Retrying in {delay}s ...")
                    await asyncio.sleep(delay)
                else:
                    print(f"❌ All {max_retries} connection attempts failed. Giving up.")
                    await self.output_queue.put({
                        "type": "error",
                        "data": "Failed to connect to AI service after multiple attempts. Please try again."
                    })
            except Exception as e:
                print(f"Error in LiveAgent (attempt {attempt}/{max_retries}): {e}")
                traceback.print_exc()
                if attempt < max_retries:
                    delay = base_delay * (2 ** (attempt - 1))
                    print(f"   Retrying in {delay}s ...")
                    await asyncio.sleep(delay)
                else:
                    print(f"❌ All {max_retries} connection attempts failed.")
                    await self.output_queue.put({
                        "type": "error",
                        "data": "AI service connection failed. Please try again."
                    })