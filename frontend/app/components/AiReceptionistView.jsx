"use client";

import { useEffect, useRef, useState } from "react";
import {
  Mic,
  MicOff,
  Send,
  Bot,
  User,
  Volume2,
  AlertCircle,
  Loader2,
  Languages,
} from "lucide-react";
import { apiRequest } from "../../lib/api";
// Adjust this path if your project layout differs. The file is
// frontend/app/components/micPcmStream.js ("@/" maps to the frontend root).
import { startPcmStream } from "@/app/components/micPcmStream";
import { VAD_CONFIG } from "@/app/components/vadConfig";
import { gsap, useGSAP, tactilePressProps } from "@/lib/gsap";
import { toast } from "sonner";
import { BookingActionCard } from "@/components/ui/BookingActionCard";
import { BookingConfirmedSummary } from "@/components/ui/BookingConfirmedBadge";
import { DoctorDirectoryCard } from "@/components/ui/DoctorDirectoryCard";
import { EmergencyEscalationCard } from "@/components/ui/EmergencyEscalationCard";

const VOICE_WS_URL = process.env.NEXT_PUBLIC_VOICE_WS_URL || null;

function getVoiceWsUrl() {
  if (VOICE_WS_URL) return VOICE_WS_URL;
  if (typeof window !== "undefined") {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.hostname}:8000/api/voice`;
  }
  return "ws://localhost:8000/api/voice";
}

// Languages the assistant can both understand (Sarvam STT)
// and speak (Sarvam TTS). Codes are BCP-47.
const LANGUAGES = [
  { code: "en-IN", label: "English" },
  { code: "hi-IN", label: "हिन्दी (Hindi)" },
  { code: "bn-IN", label: "বাংলা (Bengali)" },
  { code: "ta-IN", label: "தமிழ் (Tamil)" },
  { code: "te-IN", label: "తెలుగు (Telugu)" },
  { code: "kn-IN", label: "ಕನ್ನಡ (Kannada)" },
  { code: "ml-IN", label: "മലയാളം (Malayalam)" },
  { code: "mr-IN", label: "मराठी (Marathi)" },
  { code: "gu-IN", label: "ગુજરાતી (Gujarati)" },
  { code: "pa-IN", label: "ਪੰਜਾਬੀ (Punjabi)" },
  { code: "od-IN", label: "ଓଡ଼ିଆ (Odia)" },
];

const DEFAULT_LANGUAGE = "en-IN";
const LANGUAGE_STORAGE_KEY = "voiceLanguage";

// Must match SAMPLE_RATE in backend/services/text_to_speech.py
const TTS_SAMPLE_RATE = 24000;
const PREFILL_SECONDS = 0.1;
const PREFILL_TIMEOUT_MS = 150;
const START_LEAD_SECONDS = 0.05;

const nowLabel = () =>
  new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export default function AiReceptionistView({ user, onBookViaUi, onBookingConfirmed }) {
  const [isSessionActive, setIsSessionActive] = useState(false);
  const [confirmedBooking, setConfirmedBooking] = useState(null);
  const [emergencyAlert, setEmergencyAlert] = useState(null);
  const [connectionStatus, setConnectionStatus] = useState("Idle");
  const [error, setError] = useState("");
  const [assistantState, setAssistantState] = useState(null); // null = listening, "thinking", "speaking"
  const [duration, setDuration] = useState(0);
  const [textInput, setTextInput] = useState("");
  const [sendingText, setSendingText] = useState(false);

  // Chosen before the conversation starts; locked while it runs.
  const [language, setLanguage] = useState(DEFAULT_LANGUAGE);

  // Chat messages list
  const [messages, setMessages] = useState([
    {
      id: "init",
      sender: "ai",
      text: "Hello! I'm MediVoice AI. How can I assist you with City Care Hospital services or appointments today?",
      time: "Just now",
    },
  ]);

  // Live (not yet final) user transcript, if the backend sends partials.
  const [currentTranscript, setCurrentTranscript] = useState("");
  const [streamingAiText, setStreamingAiText] = useState("");
  const [bookingSuggestions, setBookingSuggestions] = useState(null);
  const [doctorPopup, setDoctorPopup] = useState(null);
  const [showOtherInput, setShowOtherInput] = useState(false);
  const [otherText, setOtherText] = useState("");
  const otherInputRef = useRef(null);

  // Turn tracking to drop stale messages/deltas after barge-in.
  const activeTurnIdRef = useRef(null);
  const interruptedTurnIdsRef = useRef(new Set());

  // Client-side Silero VAD gating state.
  const vadRef = useRef(null);
  const vadActiveRef = useRef(false);
  const vadSpeakingRef = useRef(false);
  const prePadChunksRef = useRef([]);
  const bargeInTimerRef = useRef(null);
  const assistantStateRef = useRef(null);

  useEffect(() => {
    assistantStateRef.current = assistantState;
  }, [assistantState]);

  // Stops the 16 kHz PCM mic stream (AudioWorklet) started for STT.
  const stopMicRef = useRef(null);
  const streamRef = useRef(null);
  const socketRef = useRef(null);
  const audioContextRef = useRef(null);
  const nextAudioTimeRef = useRef(0);
  const sourcesRef = useRef([]);
  const timerRef = useRef(null);
  const chatBottomRef = useRef(null);

  // The backend streams raw linear16; a chunk can end mid-sample.
  const carryByteRef = useRef(null);
  // Decoded audio held back briefly so network jitter
  // does not cause gaps/crackle between chunks.
  const pendingAudioRef = useRef([]);
  const playbackStartedRef = useRef(false);
  const prefillTimerRef = useRef(null);

  function addMessage(sender, text) {
    setMessages((prev) => [
      ...prev,
      {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        sender,
        text,
        time: nowLabel(),
      },
    ]);
  }

  // Auto-scroll chat
  useEffect(() => {
    chatBottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, currentTranscript, bookingSuggestions, doctorPopup]);

  // Duration timer
  useEffect(() => {
    if (isSessionActive) {
      timerRef.current = setInterval(() => {
        setDuration((prev) => prev + 1);
      }, 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
      setDuration(0);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isSessionActive]);

  // Restore the language the caller picked last time.
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);

      if (saved && LANGUAGES.some((item) => item.code === saved)) {
        setLanguage(saved);
      }
    } catch {
      // Storage unavailable (private mode) - keep the default.
    }
  }, []);

  // Pre-warm Silero VAD JS/ONNX/WASM assets in the background as soon as the
  // logged-in receptionist view mounts so starting a call is near-instant.
  useEffect(() => {
    if (!VAD_CONFIG.enableClientVad || typeof window === "undefined") return;
    const warm = () => {
      import("@ricky0123/vad-web").catch(() => {});
      [
        "/vad/silero_vad_legacy.onnx",
        "/vad/ort-wasm-simd-threaded.wasm",
        "/vad/vad.worklet.bundle.min.js",
      ].forEach((asset) => {
        fetch(asset, { cache: "force-cache" }).catch(() => {});
      });
    };
    const idleId =
      typeof window.requestIdleCallback === "function"
        ? window.requestIdleCallback(warm, { timeout: 1500 })
        : setTimeout(warm, 300);
    return () => {
      if (typeof window.cancelIdleCallback === "function" && typeof idleId === "number") {
        window.cancelIdleCallback(idleId);
      } else {
        clearTimeout(idleId);
      }
    };
  }, []);

  function handleLanguageChange(code) {
    setLanguage(code);
    const chosen = LANGUAGES.find((item) => item.code === code);
    toast.info(`Conversation language set to ${chosen?.label || code}`, {
      id: "voice-lang-change",
    });

    try {
      window.localStorage.setItem(LANGUAGE_STORAGE_KEY, code);
    } catch {
      // Ignore storage errors.
    }
  }

  const formatTimer = (sec) => {
    const m = Math.floor(sec / 60)
      .toString()
      .padStart(2, "0");
    const s = (sec % 60).toString().padStart(2, "0");
    return `${m}:${s}`;
  };

  /*
   * Create (and unlock) the playback context. Called from the
   * Start button click so browsers that require a user gesture
   * (Safari / iOS) allow audio later.
   *
   * Uses the hardware's native rate; the 24 kHz PCM is declared on
   * each AudioBuffer so Web Audio resamples it with its high-quality
   * resampler (forcing a 24 kHz context sounds muffled on many devices).
   */
  function ensureAudioContext() {
    if (!audioContextRef.current) {
      audioContextRef.current = new AudioContext();
    }

    const audioContext = audioContextRef.current;

    if (audioContext.state === "suspended") {
      audioContext.resume().catch(() => {});
    }

    return audioContext;
  }

  function flushPendingAudio() {
    if (prefillTimerRef.current) {
      clearTimeout(prefillTimerRef.current);
      prefillTimerRef.current = null;
    }

    const audioContext = audioContextRef.current;
    const pending = pendingAudioRef.current;

    if (!audioContext || pending.length === 0) return;

    if (!playbackStartedRef.current) {
      playbackStartedRef.current = true;
      nextAudioTimeRef.current = audioContext.currentTime + START_LEAD_SECONDS;
    }

    pendingAudioRef.current = [];

    for (const float32 of pending) {
      const audioBuffer = audioContext.createBuffer(
        1,
        float32.length,
        TTS_SAMPLE_RATE,
      );
      audioBuffer.copyToChannel(float32, 0);

      const source = audioContext.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(audioContext.destination);

      sourcesRef.current.push(source);
      source.onended = () => {
        sourcesRef.current = sourcesRef.current.filter(
          (item) => item !== source,
        );
      };

      const currentTime = audioContext.currentTime;
      if (nextAudioTimeRef.current < currentTime) {
        nextAudioTimeRef.current = currentTime;
      }

      source.start(nextAudioTimeRef.current);
      nextAudioTimeRef.current += audioBuffer.duration;
    }
  }

  // Play raw linear16 PCM chunk from backend
  async function playPCMChunk(arrayBuffer) {
    try {
      const audioContext = ensureAudioContext();

      if (audioContext.state === "suspended") {
        await audioContext.resume();
      }

      let data = new Uint8Array(arrayBuffer);

      // Rejoin a byte left over from an odd-length chunk so
      // 16-bit samples never shift across chunk boundaries.
      if (carryByteRef.current !== null) {
        const rejoined = new Uint8Array(data.length + 1);
        rejoined[0] = carryByteRef.current;
        rejoined.set(data, 1);
        data = rejoined;
      }

      const usableBytes = data.byteLength - (data.byteLength % 2);

      if (usableBytes === data.byteLength) {
        carryByteRef.current = null;
      } else if (data.byteLength > 0) {
        carryByteRef.current = data[usableBytes];
      }

      if (usableBytes === 0) return;

      const int16 = new Int16Array(data.slice(0, usableBytes).buffer);
      const float32 = new Float32Array(int16.length);
      for (let i = 0; i < int16.length; i++) {
        float32[i] = int16[i] / 32768;
      }

      pendingAudioRef.current.push(float32);

      if (playbackStartedRef.current) {
        flushPendingAudio();
        return;
      }

      const pendingSeconds = pendingAudioRef.current.reduce(
        (total, chunk) => total + chunk.length / TTS_SAMPLE_RATE,
        0,
      );

      if (pendingSeconds >= PREFILL_SECONDS) {
        flushPendingAudio();
        return;
      }

      // Never strand a short reply in the prebuffer.
      if (!prefillTimerRef.current) {
        prefillTimerRef.current = setTimeout(
          flushPendingAudio,
          PREFILL_TIMEOUT_MS,
        );
      }
    } catch (err) {
      console.error("Audio playback error:", err);
    }
  }

  function stopPlayback() {
    for (const source of sourcesRef.current) {
      try {
        source.stop();
      } catch {
        // Source may already have stopped.
      }
    }
    sourcesRef.current = [];
    nextAudioTimeRef.current = 0;

    if (prefillTimerRef.current) {
      clearTimeout(prefillTimerRef.current);
      prefillTimerRef.current = null;
    }

    pendingAudioRef.current = [];
    playbackStartedRef.current = false;
    carryByteRef.current = null;

    setAssistantState(null);
  }

  // True while `socket` is still the live session socket.
  function isCurrentSocket(socket) {
    return socketRef.current === socket && socket.readyState === WebSocket.OPEN;
  }

  async function startSession() {
    try {
      setError("");
      setAssistantState(null);
      setCurrentTranscript("");
      setConnectionStatus("Connecting...");

      // Runs inside the click handler, so the browser allows audio.
      ensureAudioContext();

      const socket = new WebSocket(
        `${getVoiceWsUrl()}?lang=${encodeURIComponent(language)}`,
      );
      socket.binaryType = "arraybuffer";
      socketRef.current = socket;

      socket.onopen = async () => {
        try {
          setConnectionStatus("Connected");
          const chosen = LANGUAGES.find((item) => item.code === language);
          toast.success(
            `Voice receptionist connected (${chosen?.label || language})`,
            { id: "voice-session-status" },
          );

          const stream = await navigator.mediaDevices.getUserMedia({
            audio: {
              echoCancellation: true,
              noiseSuppression: true,
              autoGainControl: false,
              channelCount: 1,
            },
          });

          // The user may have ended the session while the
          // permission prompt was open.
          if (!isCurrentSocket(socket)) {
            stream.getTracks().forEach((track) => track.stop());
            return;
          }

          streamRef.current = stream;
          const sharedAudioCtx = ensureAudioContext();

          // Start microphone PCM capture IMMEDIATELY so the user can speak
          // right away without waiting 5-7s for Silero VAD ONNX/WASM to boot.
          // While Silero VAD initializes in the background, the RMS loudness
          // gate already blocks quiet ambient noise and flushes speech cleanly.
          vadActiveRef.current = false;
          vadSpeakingRef.current = false;
          prePadChunksRef.current = [];
          let lastLoudAt = 0;
          let utteranceStartedSent = false;
          let rmsEndTimer = null;
          const clearRmsEndTimer = () => {
            if (rmsEndTimer) {
              clearTimeout(rmsEndTimer);
              rmsEndTimer = null;
            }
          };
          const isCurrentlyLoud = () =>
            Date.now() - lastLoudAt <= (VAD_CONFIG.rmsHoldoverMs ?? 450);
          const emitSpeechStartWithPad = () => {
            if (utteranceStartedSent || socket.readyState !== WebSocket.OPEN) return;
            utteranceStartedSent = true;
            for (const padPcm of prePadChunksRef.current) {
              socket.send(padPcm);
            }
            prePadChunksRef.current = [];
            socket.send(
              JSON.stringify({
                type: "speech_start",
                timestamp_ms: Date.now(),
                turn_id: activeTurnIdRef.current,
              }),
            );
          };

          // Stream 16 kHz PCM16 frames on the shared AudioContext for AEC.
          const stopMic = await startPcmStream(
            stream,
            (pcm) => {
              if (socket.readyState !== WebSocket.OPEN) return;
              const samples = new Int16Array(pcm);
              let sumSq = 0;
              for (let i = 0; i < samples.length; i += 1) {
                const s = samples[i] / 32768;
                sumSq += s * s;
              }
              const rms = samples.length > 0 ? Math.sqrt(sumSq / samples.length) : 0;
              const nowMs = Date.now();
              if (rms >= (VAD_CONFIG.minRmsThreshold ?? 0.014)) {
                lastLoudAt = nowMs;
              }
              const isLoudEnough = isCurrentlyLoud();

              if (!vadActiveRef.current) {
                // Fast RMS-gated mode while Silero VAD warms up in background.
                if (isLoudEnough) {
                  clearRmsEndTimer();
                  if (!utteranceStartedSent) {
                    emitSpeechStartWithPad();
                  }
                  socket.send(pcm);
                } else {
                  if (utteranceStartedSent && !rmsEndTimer) {
                    rmsEndTimer = setTimeout(() => {
                      rmsEndTimer = null;
                      if (!vadActiveRef.current && utteranceStartedSent && socket.readyState === WebSocket.OPEN) {
                        utteranceStartedSent = false;
                        socket.send(
                          JSON.stringify({
                            type: "speech_end",
                            timestamp_ms: Date.now(),
                            turn_id: activeTurnIdRef.current,
                          }),
                        );
                      }
                    }, 900);
                  }
                  const buf = prePadChunksRef.current;
                  buf.push(pcm);
                  if (buf.length > 3) buf.shift();
                }
                return;
              }

              // Silero VAD + RMS dual-gated mode once VAD is active.
              if (vadSpeakingRef.current && isLoudEnough) {
                if (!utteranceStartedSent) {
                  emitSpeechStartWithPad();
                }
                socket.send(pcm);
              } else {
                // Keep ~preSpeechPadFrames (~200-300ms = 3 chunks) for onset padding.
                const buf = prePadChunksRef.current;
                buf.push(pcm);
                if (buf.length > 3) buf.shift();
              }
            },
            { audioContext: sharedAudioCtx },
          );

          // Session ended while the audio worklet was loading.
          if (!isCurrentSocket(socket)) {
            clearRmsEndTimer();
            await stopMic();
            stream.getTracks().forEach((track) => track.stop());
            return;
          }

          stopMicRef.current = async () => {
            clearRmsEndTimer();
            await stopMic();
          };
          setIsSessionActive(true);

          // Initialize Silero VAD asynchronously in the background so it never
          // blocks the user from speaking immediately after connecting.
          if (VAD_CONFIG.enableClientVad) {
            (async () => {
              try {
                const { MicVAD } = await import("@ricky0123/vad-web");
                if (!isCurrentSocket(socket)) return;
                const vad = await MicVAD.new({
                  audioContext: sharedAudioCtx,
                  getStream: async () => stream,
                  pauseStream: async () => {},
                  baseAssetPath: "/vad/",
                  onnxWASMBasePath: "/vad/",
                  positiveSpeechThreshold: VAD_CONFIG.positiveSpeechThreshold,
                  negativeSpeechThreshold: VAD_CONFIG.negativeSpeechThreshold,
                  minSpeechFrames: VAD_CONFIG.minSpeechFrames,
                  redemptionFrames: VAD_CONFIG.redemptionFrames,
                  preSpeechPadFrames: VAD_CONFIG.preSpeechPadFrames,
                  onSpeechStart: () => {
                    console.info("[VAD] speech_start");
                    clearRmsEndTimer();
                    vadSpeakingRef.current = true;
                    utteranceStartedSent = false;
                    if (bargeInTimerRef.current) {
                      clearTimeout(bargeInTimerRef.current);
                      bargeInTimerRef.current = null;
                    }
                    // False-barge-in protection: require minBargeInMs of loud, VAD-confirmed speech.
                    if (assistantStateRef.current === "speaking" || assistantStateRef.current === "thinking") {
                      const targetTurnId = activeTurnIdRef.current;
                      bargeInTimerRef.current = setTimeout(() => {
                        bargeInTimerRef.current = null;
                        if (!vadSpeakingRef.current || !utteranceStartedSent) return;
                        if (targetTurnId) {
                          interruptedTurnIdsRef.current.add(targetTurnId);
                        }
                        activeTurnIdRef.current = null;
                        setStreamingAiText("");
                        stopPlayback();
                        if (socket.readyState === WebSocket.OPEN) {
                          socket.send(
                            JSON.stringify({
                              type: "barge_in",
                              turn_id: targetTurnId,
                              timestamp_ms: Date.now(),
                            }),
                          );
                        }
                      }, VAD_CONFIG.minBargeInMs);
                    }
                    if (isCurrentlyLoud()) {
                      emitSpeechStartWithPad();
                    }
                  },
                  onVADMisfire: () => {
                    vadSpeakingRef.current = false;
                    utteranceStartedSent = false;
                    if (bargeInTimerRef.current) {
                      clearTimeout(bargeInTimerRef.current);
                      bargeInTimerRef.current = null;
                    }
                  },
                  onSpeechEnd: () => {
                    console.info("[VAD] speech_end");
                    const shouldNotifyEnd = utteranceStartedSent;
                    vadSpeakingRef.current = false;
                    utteranceStartedSent = false;
                    if (bargeInTimerRef.current) {
                      clearTimeout(bargeInTimerRef.current);
                      bargeInTimerRef.current = null;
                    }
                    if (shouldNotifyEnd && socket.readyState === WebSocket.OPEN) {
                      socket.send(
                        JSON.stringify({
                          type: "speech_end",
                          timestamp_ms: Date.now(),
                          turn_id: activeTurnIdRef.current,
                        }),
                      );
                    }
                  },
                });
                if (isCurrentSocket(socket)) {
                  clearRmsEndTimer();
                  await vad.start();
                  vadRef.current = vad;
                  if (utteranceStartedSent) {
                    if (isCurrentlyLoud()) {
                      vadSpeakingRef.current = true;
                    } else {
                      utteranceStartedSent = false;
                      socket.send(
                        JSON.stringify({
                          type: "speech_end",
                          timestamp_ms: Date.now(),
                          turn_id: activeTurnIdRef.current,
                        }),
                      );
                    }
                  }
                  vadActiveRef.current = true;
                  console.info("[VAD] Silero VAD started on shared AudioContext");
                } else {
                  vad.destroy();
                }
              } catch (vadErr) {
                console.warn("[VAD] Silero VAD unavailable, keeping RMS-gated PCM stream:", vadErr);
                vadActiveRef.current = false;
              }
            })();
          }
        } catch (err) {
          console.error("Microphone error:", err);

          const denied =
            err?.name === "NotAllowedError" || err?.name === "NotFoundError";

          setError(
            denied
              ? "Could not access microphone. Please allow microphone permissions."
              : "Could not start audio capture.",
          );
          cleanup();
          setConnectionStatus("Disconnected");
        }
      };

      socket.onmessage = async (event) => {
        if (typeof event.data === "string") {
          try {
            const data = JSON.parse(event.data);
            const turnId = data.turn_id || null;

            // Drop stale messages from an interrupted or superseded turn.
            if (
              turnId &&
              data.type !== "ai_thinking" &&
              data.type !== "interrupt" &&
              (interruptedTurnIdsRef.current.has(turnId) ||
                (activeTurnIdRef.current && turnId !== activeTurnIdRef.current))
            ) {
              return;
            }

            // User transcript. Final ones become chat messages
            // straight away (no stale-state lookups).
            if (data.type === "transcript" && data.transcript) {
              if (data.is_final === false) {
                setCurrentTranscript(data.transcript);
              } else {
                setCurrentTranscript("");
                addMessage("user", data.transcript);
              }
            }

            if (data.type === "ai_thinking") {
              if (turnId) activeTurnIdRef.current = turnId;
              setStreamingAiText("");
              setAssistantState("thinking");
            }

            if (data.type === "text_delta" && data.delta) {
              setStreamingAiText((prev) => prev + data.delta);
            }

            if (data.type === "ai_response" && data.response) {
              setStreamingAiText("");
              addMessage("ai", data.response);
              if (
                data.appointment ||
                /appointment.*(?:confirmed|booked|scheduled)/i.test(data.response)
              ) {
                const apt = data.appointment || {};
                const aptId = apt.appointment_id || apt.id || "";
                const doctor = apt.doctor_name || apt.doctor || "City Care Physician";
                const dept = apt.department || apt.service || "";
                const dateTime = apt.date_time || apt.appointment_start || "Confirmed via voice";
                if (data.appointment) {
                  setConfirmedBooking({ id: aptId, doctor, department: dept, dateTime });
                }
                toast.success(
                  `Appointment booked${apt.doctor_name ? ` with ${doctor}` : ""}`,
                  { id: "voice-booking-confirmed" },
                );
                if (onBookingConfirmed) onBookingConfirmed(aptId);
              }
            }

            // Backend could not process the turn (shown, not spoken).
            if (data.type === "fallback" && data.message) {
              setStreamingAiText("");
              addMessage("ai", data.message);
            }

            if (data.type === "ai_done") {
              setStreamingAiText("");
              setAssistantState(null);
            }

            if (data.type === "booking_suggestions" && Array.isArray(data.options)) {
              setBookingSuggestions(data);
              setDoctorPopup(null);
              setShowOtherInput(false);
              setOtherText("");
            }

            if (data.type === "doctor_directory_popup" && Array.isArray(data.doctors)) {
              setDoctorPopup(data);
            }

            if (data.type === "emergency_escalation") {
              setEmergencyAlert({
                priority: data.priority || "critical",
                message: data.message || "Please contact our 24/7 Emergency Desk immediately.",
                contacts: Array.isArray(data.contacts) ? data.contacts : [],
              });
              setBookingSuggestions(null);
              setShowOtherInput(false);
              setOtherText("");
              toast.warning(
                data.message || "Emergency escalation — immediate contact numbers displayed",
                { id: "voice-emergency-escalation" },
              );
            }

            if (data.type === "booking_confirmed") {
              const apt = data.appointment || data;
              const aptId = apt.appointment_id || apt.id || "";
              const doctor = apt.doctor_name || apt.doctor || "Hospital Physician";
              const dept = apt.department || apt.service || "";
              const dateTime = apt.date_time || apt.appointment_start || "Scheduled";
              setConfirmedBooking({ id: aptId, doctor, department: dept, dateTime });
              toast.success(
                `Appointment booked with ${doctor}${dept ? ` (${dept})` : ""} for ${dateTime}`,
                { id: "voice-booking-confirmed" },
              );
              if (onBookingConfirmed) onBookingConfirmed(aptId);
            }

            if (data.type === "booking_suggestions_clear") {
              setBookingSuggestions(null);
              setShowOtherInput(false);
              setOtherText("");
            }

            if (data.type === "error") {
              setStreamingAiText("");
              setError(data.message || "Voice service error occurred.");
            }

            // Barge-in: stop any AI audio already queued or playing.
            if (data.type === "clear_audio" || data.type === "interrupt") {
              if (turnId) interruptedTurnIdsRef.current.add(turnId);
              if (activeTurnIdRef.current) {
                interruptedTurnIdsRef.current.add(activeTurnIdRef.current);
              }
              activeTurnIdRef.current = null;
              setStreamingAiText("");
              stopPlayback();
            }
          } catch (err) {
            console.error("Could not parse backend message:", err);
          }
          return;
        }

        // Binary PCM chunk
        if (event.data instanceof ArrayBuffer) {
          setAssistantState("speaking");
          await playPCMChunk(event.data);
        } else if (event.data instanceof Blob) {
          const buffer = await event.data.arrayBuffer();
          setAssistantState("speaking");
          await playPCMChunk(buffer);
        }
      };

      socket.onerror = () => {
        setConnectionStatus("Error");
        const msg =
          "Unable to connect to AI voice backend. Start the backend with: uvicorn main:app --reload";
        setError(msg);
        toast.error("Connection lost. Reconnecting to MediVoice AI...", {
          id: "voice-ws-error",
        });
      };

      socket.onclose = () => {
        cleanup();
        setConnectionStatus("Disconnected");
        setIsSessionActive(false);
      };
    } catch (err) {
      const msg =
        err?.name === "NotAllowedError" || err?.name === "PermissionDeniedError"
          ? "Microphone access denied — please allow mic permissions"
          : "Failed to start voice session.";
      setError(msg);
      toast.error(msg, { id: "voice-start-error" });
      setConnectionStatus("Disconnected");
    }
  }

  function processUiEvent(data) {
    if (!data || typeof data !== "object") return;

    if (data.type === "emergency_escalation") {
      setEmergencyAlert({
        priority: data.priority || "critical",
        message: data.message || "Please contact our 24/7 Emergency Desk immediately.",
        contacts: Array.isArray(data.contacts) ? data.contacts : [],
      });
      setBookingSuggestions(null);
      setShowOtherInput(false);
      setOtherText("");
      toast.warning(
        data.message || "Emergency escalation — immediate contact numbers displayed",
        { id: "voice-emergency-escalation" },
      );
      return;
    }

    if (data.type === "booking_confirmed") {
      const apt = data.appointment || data;
      const aptId = apt.appointment_id || apt.id || "";
      const doctor = apt.doctor_name || apt.doctor || "Hospital Physician";
      const dept = apt.department || apt.service || "";
      const dateTime = apt.date_time || apt.appointment_start || "Scheduled";
      setConfirmedBooking({ id: aptId, doctor, department: dept, dateTime });
      toast.success(
        `Appointment booked with ${doctor}${dept ? ` (${dept})` : ""} for ${dateTime}`,
        { id: "voice-booking-confirmed" },
      );
      if (onBookingConfirmed) onBookingConfirmed(aptId);
      return;
    }

    if (data.type === "booking_suggestions" && Array.isArray(data.options)) {
      setBookingSuggestions(data);
      setDoctorPopup(null);
      setShowOtherInput(false);
      setOtherText("");
      return;
    }

    if (data.type === "doctor_directory_popup" && Array.isArray(data.doctors)) {
      setDoctorPopup(data);
      return;
    }

    if (data.type === "booking_suggestions_clear") {
      setBookingSuggestions(null);
      setShowOtherInput(false);
      setOtherText("");
    }
  }

  async function sendHttpChatTurn({ transcript = "", selection = null, userEcho = "" }) {
    if (userEcho) {
      addMessage("user", userEcho);
    }
    setSendingText(true);
    setAssistantState("thinking");

    try {
      const res = await apiRequest("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          transcript,
          language,
          ...(selection ? { selection } : {}),
        }),
      });

      if (!res.ok) {
        let errDetail = "Unable to reach AI Receptionist.";
        try {
          const errJson = await res.json();
          if (typeof errJson?.detail === "string" && errJson.detail) {
            errDetail = errJson.detail;
          }
        } catch {
          // ignore json parse failure
        }
        throw new Error(errDetail);
      }

      const data = await res.json();
      const replyText =
        data.response || "I am here to help you with City Care Hospital services.";
      addMessage("ai", replyText);

      if (Array.isArray(data.ui_events)) {
        for (const ev of data.ui_events) {
          processUiEvent(ev);
        }
      }

      if (
        (!Array.isArray(data.ui_events) ||
          !data.ui_events.some((ev) => ev?.type === "booking_confirmed")) &&
        /appointment.*(?:confirmed|booked|scheduled|rescheduled|cancelled)/i.test(replyText)
      ) {
        const label = /cancelled/i.test(replyText)
          ? "Appointment cancelled"
          : /rescheduled/i.test(replyText)
            ? "Appointment rescheduled"
            : "Appointment booked";
        toast.success(label, { id: "voice-booking-confirmed" });
        if (onBookingConfirmed) onBookingConfirmed("");
      }
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Could not reach the AI Receptionist. Please try again.";
      toast.error(msg, { id: "chat-turn-error" });
      addMessage("ai", msg);
    } finally {
      setSendingText(false);
      setAssistantState(null);
    }
  }

  function handleSelectSuggestion(option) {
    if (!bookingSuggestions) return;
    const selectionPayload = {
      suggestion_id: bookingSuggestions.suggestion_id,
      option_id: option.id,
    };
    setBookingSuggestions(null);
    setShowOtherInput(false);
    setOtherText("");

    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(
        JSON.stringify({
          type: "select_option",
          ...selectionPayload,
        }),
      );
      return;
    }

    void sendHttpChatTurn({
      transcript: option.label || "",
      selection: selectionPayload,
      userEcho: option.label || "",
    });
  }

  function handleDismissSuggestions() {
    if (!bookingSuggestions) return;
    setBookingSuggestions(null);
    setShowOtherInput(false);
    setOtherText("");
    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "text_input", text: "Never mind, cancel that." }));
      return;
    }
    void sendHttpChatTurn({
      transcript: "Never mind, cancel that.",
      userEcho: "",
    });
  }

  function handleQuickPrompt(promptText) {
    if (sendingText) return;
    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "text_input", text: promptText }));
      return;
    }
    void sendHttpChatTurn({
      transcript: promptText,
      userEcho: promptText,
    });
  }

  function handleOtherSubmit(e) {
    e.preventDefault();
    const val = otherText.trim();
    if (!val) return;
    setBookingSuggestions(null);
    setShowOtherInput(false);
    setOtherText("");

    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "text_input", text: val }));
      return;
    }

    void sendHttpChatTurn({
      transcript: val,
      userEcho: val,
    });
  }

  function cleanup() {
    setBookingSuggestions(null);
    setShowOtherInput(false);
    setOtherText("");
    if (bargeInTimerRef.current) {
      clearTimeout(bargeInTimerRef.current);
      bargeInTimerRef.current = null;
    }
    if (vadRef.current) {
      try {
        vadRef.current.destroy();
      } catch {
        // Ignore VAD cleanup errors.
      }
      vadRef.current = null;
    }
    vadActiveRef.current = false;
    vadSpeakingRef.current = false;
    prePadChunksRef.current = [];

    // Stop the PCM capture (worklet + its AudioContext).
    if (stopMicRef.current) {
      stopMicRef.current();
      stopMicRef.current = null;
    }

    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }

    if (socketRef.current) {
      socketRef.current.onclose = null;
      socketRef.current.close();
      socketRef.current = null;
    }

    stopPlayback();

    if (audioContextRef.current) {
      audioContextRef.current.close().catch(() => {});
      audioContextRef.current = null;
    }

    nextAudioTimeRef.current = 0;
  }

  function endSession() {
    cleanup();
    setIsSessionActive(false);
    setCurrentTranscript("");
    setConnectionStatus("Idle");
    toast.info("Voice session ended", { id: "voice-session-status" });
  }

  useEffect(() => {
    return () => cleanup();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSendText = async (e) => {
    e.preventDefault();
    if (!textInput.trim() || sendingText) return;

    const userText = textInput.trim();
    setTextInput("");

    // If WebSocket is actively connected, send directly through the real-time turn pipeline
    if (socketRef.current && socketRef.current.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: "text_input",
          text: userText,
        })
      );
      return;
    }

    // Otherwise, send over HTTP /api/chat which uses the same LangGraph orchestrator
    await sendHttpChatTurn({
      transcript: userText,
      userEcho: userText,
    });
  };

  // The language can only change before a conversation starts.
  const languageLocked =
    isSessionActive || connectionStatus === "Connecting...";

  const voiceScopeRef = useRef(null);
  const pulseRingRef = useRef(null);
  const waveformRef = useRef(null);
  const transcriptRef = useRef(null);
  const samplePromptsRef = useRef(null);
  const prevMsgCountRef = useRef(messages.length);

  // Breathing pulse ring around mic CTA
  useGSAP(
    () => {
      const ring = pulseRingRef.current;
      if (!ring) return;
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          ring,
          { scale: 1, opacity: 0.45 },
          {
            scale: 1.18,
            opacity: 0,
            duration: 1.6,
            repeat: -1,
            ease: "power2.inOut",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: voiceScopeRef, dependencies: [isSessionActive, assistantState] },
  );

  // Live audio waveform bars tied to active/listening/speaking state
  useGSAP(
    () => {
      const container = waveformRef.current;
      if (!container) return;
      const bars = container.querySelectorAll("[data-wave-bar]");
      if (!bars.length) return;

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        if (!isSessionActive) {
          gsap.to(bars, {
            scaleY: 0.25,
            duration: 0.25,
            ease: "power2.out",
            overwrite: "auto",
          });
          return;
        }
        const isSpeaking = assistantState === "speaking";
        gsap.fromTo(
          bars,
          { scaleY: 0.3 },
          {
            scaleY: isSpeaking ? 1 : 0.72,
            duration: isSpeaking ? 0.35 : 0.55,
            repeat: -1,
            yoyo: true,
            ease: "sine.inOut",
            stagger: { each: 0.05, from: "center", repeat: -1, yoyo: true },
          },
        );
      });
      return () => mm.revert();
    },
    { scope: waveformRef, dependencies: [isSessionActive, assistantState] },
  );

  // Stagger sample request pills on mount
  useGSAP(
    () => {
      const container = samplePromptsRef.current;
      if (!container) return;
      const pills = container.querySelectorAll("[data-sample-pill]");
      if (!pills.length) return;

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          pills,
          { opacity: 0, y: 8 },
          {
            opacity: 1,
            y: 0,
            duration: 0.35,
            stagger: 0.06,
            ease: "power3.out",
            clearProps: "transform",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: samplePromptsRef },
  );

  // Animate newly arriving conversation transcript bubbles
  useGSAP(
    () => {
      const container = transcriptRef.current;
      if (!container) return;
      const bubbles = container.querySelectorAll("[data-chat-bubble]");
      const prev = prevMsgCountRef.current;
      prevMsgCountRef.current = messages.length;
      if (messages.length <= prev || !bubbles.length) return;

      const newBubbles = Array.from(bubbles).slice(prev);
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          newBubbles,
          { opacity: 0, y: 10 },
          {
            opacity: 1,
            y: 0,
            duration: 0.3,
            stagger: 0.04,
            ease: "power3.out",
            clearProps: "transform",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: transcriptRef, dependencies: [messages.length] },
  );

  return (
    <div ref={voiceScopeRef} className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-border bg-card p-6 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-lg font-medium text-foreground">
            Voice Receptionist
          </h2>
          <p className="mt-1 text-sm text-muted">
            Speak or type to book appointments, check doctor availability, or ask hospital questions
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <span
            role="status"
            aria-live="polite"
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${
              isSessionActive
                ? "border-[#2A7B67]/20 bg-[#E6F2EE] text-[#2A7B67]"
                : "border-[#E2E7E1] bg-[#EEF1EC] text-[#5D6E68]"
            }`}
          >
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 rounded-full ${
                isSessionActive ? "bg-[#2A7B67]" : "bg-[#5D6E68]"
              }`}
            />
            {connectionStatus}
          </span>
        </div>
      </div>

      {/* Main Interactive Stage */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Column: Voice Console & Controls */}
        <div className="flex flex-col items-center justify-between rounded-2xl border border-border bg-card p-6 text-center sm:p-8 lg:col-span-5">
          {/* Language selector: choose before starting */}
          <div className="w-full text-left">
            <label
              htmlFor="voice-language"
              className="flex items-center gap-2 text-xs font-medium text-text"
            >
              <Languages className="h-4 w-4 text-muted" strokeWidth={1.5} aria-hidden="true" />
              Conversation language
            </label>

            <select
              id="voice-language"
              value={language}
              onChange={(e) => handleLanguageChange(e.target.value)}
              disabled={languageLocked}
              className="mt-2 h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
            >
              {LANGUAGES.map((item) => (
                <option key={item.code} value={item.code}>
                  {item.label}
                </option>
              ))}
            </select>

            <p className="mt-1.5 text-xs text-muted">
              {languageLocked
                ? "End the call to switch languages"
                : "Select before starting the call"}
            </p>
          </div>

          {/* Acoustic Indicator & Primary Mic Control */}
          <div className="my-6 flex w-full flex-col items-center">
            <div
              ref={waveformRef}
              className="flex h-12 w-full items-center justify-center gap-1.5 px-4"
              aria-hidden="true"
            >
              {[36, 58, 82, 48, 92, 64, 100, 72, 52, 86, 68, 44].map((height, idx) => (
                <div
                  key={idx}
                  data-wave-bar
                  className={`w-1 origin-bottom rounded-full transition-colors duration-200 ${
                    isSessionActive
                      ? assistantState === "speaking"
                        ? "bg-[#D97736]"
                        : "bg-[#2A7B67]"
                      : "bg-[#E2E7E1]"
                  }`}
                  style={{
                    height: `${height}%`,
                  }}
                />
              ))}
            </div>

            <p className="mt-3 font-mono text-sm font-medium tabular-nums text-text">
              {formatTimer(duration)}
            </p>

            {/* Circular Mic Button */}
            <div className="relative mt-5 flex items-center justify-center">
              <span
                ref={pulseRingRef}
                aria-hidden="true"
                className={`pointer-events-none absolute h-20 w-20 rounded-full border-2 ${
                  isSessionActive
                    ? "border-[#D97736]"
                    : "border-[#2A7B67]"
                }`}
              />
              <button
                type="button"
                onClick={isSessionActive ? endSession : startSession}
                {...tactilePressProps}
                aria-label={isSessionActive ? "Stop voice session" : "Start voice session"}
                className={`relative z-10 flex h-20 w-20 items-center justify-center rounded-full text-white transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67] focus-visible:ring-offset-2 active:scale-[0.98] ${
                  isSessionActive
                    ? assistantState === "thinking"
                      ? "bg-[#D97736]"
                      : assistantState === "speaking"
                      ? "bg-[#2A7B67]"
                      : "bg-[#C2594A] hover:bg-[#A94A3C]"
                    : "bg-[#2A7B67] hover:bg-[#216353]"
                }`}
              >
                {isSessionActive ? (
                  assistantState === "speaking" ? (
                    <Volume2 className="h-8 w-8" strokeWidth={1.5} aria-hidden="true" />
                  ) : assistantState === "thinking" ? (
                    <Loader2 className="h-8 w-8 animate-spin" strokeWidth={1.5} aria-hidden="true" />
                  ) : (
                    <MicOff className="h-8 w-8" strokeWidth={1.5} aria-hidden="true" />
                  )
                ) : (
                  <Mic className="h-8 w-8" strokeWidth={1.5} aria-hidden="true" />
                )}
              </button>
            </div>

            {/* Live Status Label (distinguishable without color alone) */}
            <div className="mt-4 min-h-10" role="status" aria-live="polite">
              <p className="text-sm font-medium text-foreground">
                {isSessionActive
                  ? assistantState === "thinking"
                    ? "Thinking — processing your request"
                    : assistantState === "speaking"
                    ? "Speaking — tap or speak to interrupt"
                    : "Listening — speak naturally"
                  : "Ready to start voice call"}
              </p>
              <p className="mt-1 max-w-xs text-xs text-muted">
                {isSessionActive
                  ? "Tap the button to end the call"
                  : "Supports English and 10 Indian languages"}
              </p>
            </div>

            {error && (
              <div
                role="alert"
                className="mt-4 flex w-full items-start gap-2 rounded-lg border border-[#C2594A]/25 bg-[#FBECE9] px-3.5 py-2.5 text-left text-xs text-[#C2594A]"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                <span>{error}</span>
              </div>
            )}
          </div>

          {/* Quick Prompts */}
          <div className="w-full border-t border-border pt-4 text-left">
            <p className="text-xs font-medium text-muted">
              Sample requests
            </p>
            <div ref={samplePromptsRef} className="mt-2 space-y-1.5">
              {[
                "I want to book an appointment with a Cardiologist.",
                "Who are the general physicians available on Monday?",
                "What are your emergency department operating hours?",
              ].map((query, i) => (
                <button
                  key={i}
                  type="button"
                  data-sample-pill
                  onClick={() => setTextInput(query)}
                  onPointerEnter={(e) => {
                    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
                      gsap.to(e.currentTarget, { y: -2, duration: 0.2, ease: "power2.out" });
                    }
                  }}
                  onPointerLeave={(e) => {
                    gsap.to(e.currentTarget, { y: 0, duration: 0.2, ease: "power2.out", clearProps: "transform" });
                  }}
                  className="w-full rounded-lg border border-transparent bg-[#F7F8F5] px-3 py-2 text-left text-xs text-[#3D4B45] transition-colors hover:border-[#E2E7E1] hover:bg-[#EEF1EC] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
                >
                  {query}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Right Column: Live Conversation Transcript */}
        <div className="flex h-[560px] flex-col rounded-2xl border border-border bg-card lg:col-span-7">
          {/* Chat Header */}
          <div className="flex items-center justify-between border-b border-border px-6 py-4">
            <div className="flex items-center gap-3">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-background text-accent">
                <Bot className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
              </div>
              <div>
                <h3 className="text-sm font-medium text-foreground">
                  Conversation transcript
                </h3>
                <p className="text-xs text-muted">
                  Live speech and text dialogue
                </p>
              </div>
            </div>
          </div>

          {/* Messages Stream */}
          <div ref={transcriptRef} className="flex-1 space-y-4 overflow-y-auto p-5 sm:p-6" aria-live="polite">
            {messages.map((msg) => {
              const isAi = msg.sender === "ai";
              return (
                <div
                  key={msg.id}
                  data-chat-bubble
                  className={`flex items-start gap-3 ${
                    isAi ? "justify-start" : "flex-row-reverse"
                  }`}
                >
                  <div
                    className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
                      isAi
                        ? "bg-accent text-white"
                        : "bg-primary text-white"
                    }`}
                  >
                    {isAi ? (
                      <Bot className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                    ) : (
                      <User className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                    )}
                  </div>

                  <div
                    className={`max-w-[82%] rounded-xl px-4 py-2.5 text-sm leading-relaxed ${
                      isAi
                        ? "border border-border bg-background text-foreground"
                        : "bg-primary text-white"
                    }`}
                  >
                    <p>{msg.text}</p>
                    <span
                      className={`mt-1 block font-mono text-[11px] tabular-nums ${
                        isAi ? "text-[#5D6E68]" : "text-white/75"
                      }`}
                    >
                      {msg.time}
                    </span>
                  </div>
                </div>
              );
            })}

            {/* Currently spoken live user transcript */}
            {currentTranscript && (
              <div className="flex items-start justify-end gap-3">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-white">
                  <User className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                </div>
                <div className="max-w-[82%] rounded-xl bg-primary/85 px-4 py-2.5 text-sm text-white">
                  <span>{currentTranscript}</span>
                </div>
              </div>
            )}

            {/* Streaming AI Text */}
            {streamingAiText && (
              <div className="flex items-start justify-start gap-3">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent text-white">
                  <Bot className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                </div>
                <div className="max-w-[82%] rounded-xl border border-border bg-background px-4 py-2.5 text-sm leading-relaxed text-foreground">
                  <p>{streamingAiText}</p>
                </div>
              </div>
            )}

            {/* AI Thinking Indicator */}
            {assistantState === "thinking" && !streamingAiText && (
              <div className="flex items-start justify-start gap-3">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent text-white">
                  <Bot className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                </div>
                <div className="flex items-center gap-2 rounded-xl border border-border bg-background px-4 py-2.5 text-xs font-medium text-muted">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" strokeWidth={1.5} aria-hidden="true" />
                  <span>Processing request</span>
                </div>
              </div>
            )}

            {/* Doctor Directory / Single Doctor Spotlight Popup (from popup_decision_node) */}
            {doctorPopup && !bookingSuggestions && (
              <DoctorDirectoryCard
                popup={doctorPopup}
                onBookDoctor={(doc) => {
                  setDoctorPopup(null);
                  handleQuickPrompt(`Book an appointment with ${doc.name}`);
                }}
                onDismiss={() => setDoctorPopup(null)}
              />
            )}

            {/* Interactive Chat Card Popup for Booking / Reschedule / Cancel */}
            {bookingSuggestions && bookingSuggestions.options?.length > 0 && (
              <BookingActionCard
                suggestions={bookingSuggestions}
                onSelect={handleSelectSuggestion}
                onDismiss={handleDismissSuggestions}
                showOtherInput={showOtherInput}
                setShowOtherInput={setShowOtherInput}
                otherText={otherText}
                setOtherText={setOtherText}
                otherInputRef={otherInputRef}
                onOtherSubmit={handleOtherSubmit}
              />
            )}

            <div ref={chatBottomRef} />
          </div>

          {/* Emergency Escalation Card (GSAP animated) */}
          {emergencyAlert && (
            <div className="border-t border-border bg-[#F7F8F5] px-5 py-4">
              <EmergencyEscalationCard
                alert={emergencyAlert}
                onDismiss={() => setEmergencyAlert(null)}
              />
            </div>
          )}

          {/* Confirmed Booking Micro-Animation Summary */}
          {confirmedBooking && (
            <div className="border-t border-border bg-[#F7F8F5] px-5 py-4">
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setConfirmedBooking(null)}
                  className="absolute right-3 top-3 text-xs text-[#5D6E68] hover:text-[#162420]"
                >
                  Dismiss
                </button>
                <BookingConfirmedSummary
                  compact
                  id={confirmedBooking.id}
                  doctor={confirmedBooking.doctor}
                  department={confirmedBooking.department}
                  dateTime={confirmedBooking.dateTime}
                />
              </div>
            </div>
          )}

          {/* Quick Action Triggers (Book / Reschedule / Cancel Card Popups) */}
          {!bookingSuggestions && (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 bg-[#FAFBF9] px-4 py-2">
              <span className="mr-1 text-[11px] font-medium text-[#5D6E68]">Quick actions:</span>
              <button
                type="button"
                disabled={sendingText}
                onClick={() => handleQuickPrompt("Cardiology")}
                className="rounded-full border border-teal-200 bg-teal-50/70 px-2.5 py-1 text-[11px] font-medium text-teal-900 transition-colors hover:bg-teal-100 disabled:opacity-50"
              >
                Book Cardiology
              </button>
              <button
                type="button"
                disabled={sendingText}
                onClick={() => handleQuickPrompt("Reschedule my appointment")}
                className="rounded-full border border-amber-200 bg-amber-50/70 px-2.5 py-1 text-[11px] font-medium text-amber-900 transition-colors hover:bg-amber-100 disabled:opacity-50"
              >
                Reschedule
              </button>
              <button
                type="button"
                disabled={sendingText}
                onClick={() => handleQuickPrompt("Cancel my appointment")}
                className="rounded-full border border-rose-200 bg-rose-50/70 px-2.5 py-1 text-[11px] font-medium text-rose-900 transition-colors hover:bg-rose-100 disabled:opacity-50"
              >
                Cancel Appointment
              </button>
            </div>
          )}

          {/* Message Input Footer - ALWAYS ACTIVE AND ACCESSIBLE */}
          <form
            onSubmit={handleSendText}
            className="rounded-b-2xl border-t border-border bg-background p-4"
          >
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder="Type a message or speak anytime"
                aria-label="Message input"
                className="h-10 flex-1 rounded-lg border border-border bg-card px-3.5 text-sm text-foreground transition-colors focus:border-accent focus:outline-none"
              />
              <button
                type="submit"
                disabled={!textInput.trim() || sendingText}
                aria-label="Send message"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-[#2A7B67] text-white transition-colors hover:bg-[#216353] disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
              >
                {sendingText ? (
                  <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.5} aria-hidden="true" />
                ) : (
                  <Send className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                )}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}