import { useEffect, useRef, useState } from "react";
import { Mic, MicOff, Volume2, VolumeX } from "lucide-react";

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  0?: { transcript?: string };
}

interface SpeechRecognitionEventLike {
  resultIndex?: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechCtor = new () => SpeechRecognitionLike;

function getSpeechCtor(): SpeechCtor | null {
  if (typeof window === "undefined") return null;
  const win = window as unknown as {
    SpeechRecognition?: SpeechCtor;
    webkitSpeechRecognition?: SpeechCtor;
  };
  return win.SpeechRecognition || win.webkitSpeechRecognition || null;
}

function hasMediaRecorder(): boolean {
  return typeof window !== "undefined" && typeof window.MediaRecorder === "function";
}

export function speakReply(text: string): void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    const synth = window.speechSynthesis;
    if (!synth || typeof SpeechSynthesisUtterance === "undefined") return;
    synth.cancel();
    const utterance = new SpeechSynthesisUtterance(text.slice(0, 500));
    synth.speak(utterance);
  } catch {
    // Graceful no-op when TTS is unavailable in WebView/jsdom.
  }
}

export interface VoiceBarProps {
  onTranscript: (text: string) => void;
  ttsEnabled: boolean;
  onToggleTts: () => void;
}

export function VoiceBar({ onTranscript, ttsEnabled, onToggleTts }: VoiceBarProps) {
  const speechCtor = getSpeechCtor();
  const canRecord = hasMediaRecorder();
  const supported = Boolean(speechCtor || canRecord);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [note, setNote] = useState("");
  const recRef = useRef<SpeechRecognitionLike | null>(null);
  const mediaRef = useRef<MediaRecorder | null>(null);

  useEffect(() => {
    return () => {
      try {
        recRef.current?.stop();
      } catch {
        // ignore teardown errors
      }
      try {
        if (mediaRef.current && mediaRef.current.state !== "inactive") {
          mediaRef.current.stop();
        }
      } catch {
        // ignore teardown errors
      }
    };
  }, []);

  const stopListening = () => {
    try {
      recRef.current?.stop();
    } catch {
      // ignore
    }
    try {
      if (mediaRef.current && mediaRef.current.state !== "inactive") {
        mediaRef.current.stop();
      }
    } catch {
      // ignore
    }
    setListening(false);
  };

  const startSpeechRecognition = (Ctor: SpeechCtor) => {
    const rec = new Ctor();
    rec.continuous = false;
    rec.interimResults = true;
    rec.lang = "en-US";
    rec.onresult = (event) => {
      let draft = "";
      let finalText = "";
      const start = event.resultIndex || 0;
      for (let i = start; i < event.results.length; i += 1) {
        const chunk = event.results[i]?.[0]?.transcript || "";
        if (event.results[i]?.isFinal) finalText += chunk;
        else draft += chunk;
      }
      setInterim(draft.trim());
      if (finalText.trim()) {
        onTranscript(finalText.trim());
        setInterim("");
        setNote("Sent dictation to AIDE Orchestrator.");
      }
    };
    rec.onerror = (evt) => {
      setNote(evt.error ? `Voice error: ${evt.error}` : "Voice capture stopped.");
      setListening(false);
    };
    rec.onend = () => {
      setListening(false);
    };
    recRef.current = rec;
    setNote("Listening...");
    setListening(true);
    rec.start();
  };

  const startMediaFallback = async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setNote("Microphone API unavailable in this WebView.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      const chunks: BlobPart[] = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunks.push(ev.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        setNote(`Captured ${chunks.length} audio frame(s). Connect STT endpoint for transcription.`);
        setListening(false);
      };
      mediaRef.current = recorder;
      recorder.start();
      setNote("Recording audio clip...");
      setListening(true);
    } catch {
      setNote("Microphone permission denied or unavailable.");
      setListening(false);
    }
  };

  const toggleCapture = () => {
    if (listening) {
      stopListening();
      return;
    }
    if (speechCtor) {
      startSpeechRecognition(speechCtor);
      return;
    }
    if (canRecord) {
      void startMediaFallback();
    }
  };

  return (
    <div className="wb-voice-bar" aria-label="Voice steering bar">
      <button
        type="button"
        className={`btn small ${listening ? "danger" : "ghost"}`}
        disabled={!supported}
        aria-pressed={listening}
        aria-label={listening ? "Stop voice input" : "Start push-to-talk voice input"}
        onClick={toggleCapture}
      >
        {listening ? <MicOff size={13} /> : <Mic size={13} />}
        <span>{listening ? "Stop" : "Push to Talk"}</span>
      </button>
      <div className="wb-voice-status" role="status">
        {interim ? (
          <span className="wb-voice-interim">{interim}</span>
        ) : !supported ? (
          <span className="muted small">Voice API unavailable in this browser/WebView; type below to steer.</span>
        ) : note ? (
          <span className="muted small">{note}</span>
        ) : (
          <span className="muted small">Voice ready ({speechCtor ? "Web Speech" : "MediaRecorder"})</span>
        )}
      </div>
      <button
        type="button"
        className={`btn small ${ttsEnabled ? "primary" : "ghost"}`}
        aria-pressed={ttsEnabled}
        aria-label={ttsEnabled ? "Disable spoken replies" : "Enable spoken replies"}
        title="Toggle TTS reply readout"
        onClick={onToggleTts}
      >
        {ttsEnabled ? <Volume2 size={13} /> : <VolumeX size={13} />}
      </button>
    </div>
  );
}
