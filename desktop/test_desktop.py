import threading
import unittest
from unittest.mock import patch, Mock
import engine


class TestDesktop(unittest.TestCase):
    def leg(self, mode="自动"):
        return engine.Leg(None, "local", None, {}, "yue", "Kiki", threading.Event(), Mock(),
                          channel=mode, openai_key="remote")

    def test_channel_cooldown_is_per_stage(self):
        leg = self.leg()
        run = Mock(side_effect=[engine.requests.Timeout(), "ok", "next", "voice"])
        self.assertEqual(leg.via("text", run), "ok")
        self.assertEqual(leg.via("text", run), "next")
        self.assertEqual(leg.via("speech", run), "voice")
        self.assertEqual([c.args[0] for c in run.call_args_list], ["百炼", "OpenAI", "OpenAI", "百炼"])

    def test_single_channel_never_falls_back(self):
        for mode in ("OpenAI", "百炼"):
            run = Mock(side_effect=ConnectionResetError())
            with self.assertRaises(ConnectionResetError):
                self.leg(mode).via("text", run)
            run.assert_called_once_with(mode, False)

    def test_asr_failover(self):
        leg = self.leg()
        leg.capture = lambda: leg.capturing.set()
        leg.interpret = lambda: None
        leg.handshake = Mock(side_effect=[ConnectionResetError(), None])
        leg.receive = leg.stop.set
        leg.connect()
        self.assertEqual(leg.asr, "OpenAI")

    def test_openai_caption_filter_and_credentials(self):
        session = Mock()
        session.post.return_value.json.return_value = {"choices": [{"message": {"content": "<SKIP>"}}]}
        self.assertIsNone(engine.translate("remote", "早上好", "zh", openai=True, detect=True, session=session))
        engine.translate("local", "早上好", "en", session=session)
        for call, host, key in zip(session.post.call_args_list, ["api.openai.com", engine.HOST], ["remote", "local"]):
            self.assertTrue(call.args[0].startswith("https://" + host + "/"))
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer " + key)
            self.assertFalse(call.kwargs["allow_redirects"])

    def test_speech_fallback_plays_once(self):
        leg = self.leg()
        leg.sink = {"index": 1}
        with patch("engine.synth", side_effect=ConnectionResetError()), patch.object(
                leg.speech, "speak", return_value=(b"12", 24000)) as speak:
            pcm, rate = leg.render("明早", Mock())
            speak.assert_called_once()
        leg.play_queue.put((engine.time.monotonic(), pcm, rate))
        with patch("engine.stream"), patch("engine.playback", side_effect=lambda *args: leg.stop.set()) as play:
            leg.play()
            play.assert_called_once()

    def test_openai_partial_and_final(self):
        leg = self.leg("OpenAI")
        leg.ws = Mock()
        leg.ws.recv_data.side_effect = [(1, engine.json.dumps({
            "type": "conversation.item.input_audio_transcription." + kind,
            "delta": "你好", "item_id": "a", "transcript": "你好"}))
            for kind in ("delta", "completed")] + [StopIteration]
        with self.assertRaises(StopIteration):
            leg.receive()
        self.assertEqual(leg.jobs.get_nowait()[1:], ("你好", False))

    def test_capture_first_frame_and_switch_rate(self):
        leg = self.leg()
        leg.source = {"name": "mic"}
        leg.capturing = threading.Event()
        reader = Mock()
        reader.read.return_value = bytes(4800)
        sizes = []
        def send(kind, audio):
            sizes.append(len(engine.base64.b64decode(audio)))
            if len(sizes) == 1:
                leg.asr = "OpenAI"
            else:
                leg.stop.set()
        leg.send = send
        with patch("engine.stream") as stream:
            stream.return_value.__enter__.return_value = (reader, 48000, 1)
            leg.capture()
        self.assertEqual(sizes, [1600, 2400])

    def test_loopback_clock_silent_and_closed(self):
        audio = Mock()
        endpoint = dict(name="Hi-Fi Cable Input", maxOutputChannels=2, defaultSampleRate=48000,
                        isLoopbackDevice=False, index=6)
        with patch("engine.devices", return_value=[endpoint]):
            with engine.clock_loopback(audio, {"isLoopbackDevice":True}):
                opts = audio.open.call_args.kwargs
                self.assertEqual(opts["output_device_index"], 6)
                self.assertEqual(opts["stream_callback"](None, 10, None, None)[0], bytes(40))
        audio.open.return_value.close.assert_called_once()

    def test_incoming_isolated(self):
        cable = dict(name="Hi-Fi Cable Output", isLoopbackDevice=False)
        phones = dict(name="Headphones [Loopback]", isLoopbackDevice=True)
        tap = dict(name="Hi-Fi Cable Input (VB-Audio) [Loopback]", isLoopbackDevice=True)
        self.assertIs(engine.incoming_device([phones, cable, tap]), tap)
        self.assertIs(engine.incoming_device([phones, cable]), cable)
        with self.assertRaises(StopIteration):
            engine.incoming_device([phones])

    def test_probe_rejects_early_disconnect(self):
        leg = self.leg("百炼")
        leg.ws = Mock()
        leg.ws.recv_data.return_value = (engine.websocket.ABNF.OPCODE_CLOSE, b"")
        with self.assertRaises(ConnectionResetError):
            leg.probe()
        leg.ws.recv_data.return_value = (engine.websocket.ABNF.OPCODE_PONG, b"ready")
        leg.probe()

    def test_remote_silence_clears_on_signal(self):
        leg = engine.Leg(None, "", {"name":"test"}, None, "zh", "Ethan", threading.Event(), Mock())
        leg.capturing = threading.Event()
        reader = Mock()
        reader.read.side_effect = [bytes(1600), bytes(1600), bytes([0,1])*800]
        def send(*args, **kwargs):
            if reader.read.call_count == 3:
                leg.stop.set()
        leg.send = send
        with patch("engine.stream") as st, patch("engine.time.monotonic", side_effect=[0,9,10,11]):
            st.return_value.__enter__.return_value = (reader, 16000, 1)
            leg.capture()
        notices = [c.args[2] for c in leg.emit.call_args_list if c.args[0]=="signal"]
        self.assertEqual(len(notices), 2)
        self.assertIn("Hi-Fi Cable Input", notices[0])
        self.assertEqual(notices[1], "")

    def test_directions(self):
        self.assertFalse(engine.route("zh", "zh"))
        self.assertFalse(engine.route(None, "zh"))
        for lang in ("yue", "en"):
            self.assertTrue(engine.route("zh", lang))
            self.assertTrue(engine.route(lang, "zh"))

    def test_tts(self):
        reply = Mock(content=b'data: {"output":{"audio":{"data":"AQACAA=="}}}\ndata: {"output":{"finish_reason":"stop"}}')
        with patch.object(engine, "post", return_value=reply) as call:
            self.assertEqual(engine.synth("fixture", "hello", "en", "Jennifer"), (bytes([1, 0, 2, 0]), 24000))
            self.assertEqual(call.call_args.args[2]["input"]["language_type"], "English")
            reply.content = b""
            with self.assertRaises(ValueError):
                engine.synth("fixture", "hello", "en", "Jennifer")

    def test_stop_before_connect(self):
        stop = threading.Event()
        stop.set()
        leg = engine.Leg(None, "", None, None, "zh", "Cherry", stop, Mock())
        with patch.object(engine.websocket, "create_connection") as dial:
            leg.connect()
            dial.assert_not_called()

    def test_reconnect(self):
        stop = threading.Event()
        leg = engine.Leg(None, "", None, None, "zh", "Cherry", stop, Mock())
        leg.ws = Mock()
        leg.handshake = Mock(side_effect=lambda: setattr(leg, "ws", Mock()))
        leg.capture = lambda: leg.capturing.set()
        leg.interpret = lambda: stop.wait(3)
        def receive():
            if leg.handshake.call_count == 1:
                raise engine.websocket.WebSocketConnectionClosedException()
            stop.set()
        leg.receive = receive
        leg.connect()
        self.assertEqual(leg.handshake.call_count, 2)

    def test_recovers_after_repeated_tls_reset(self):
        stop = threading.Event()
        leg = engine.Leg(None, "", None, None, "zh", "Cherry", stop, Mock())
        leg.capture = lambda: leg.capturing.set()
        leg.interpret = lambda: None
        leg.receive = stop.set
        leg.handshake = Mock(side_effect=[engine.ssl.SSLEOFError(), ConnectionResetError(),
                                          TimeoutError(), ConnectionError(), None])
        with patch.object(stop, "wait", return_value=False):
            leg.connect()
        self.assertEqual(leg.handshake.call_count, 5)

    def test_heartbeat_timeout(self):
        leg = engine.Leg(None, "", None, None, "zh", "Cherry", threading.Event(), Mock())
        leg.ws = Mock()
        leg.ws.recv_data.side_effect = engine.websocket.WebSocketTimeoutException()
        with patch.object(engine.time, "monotonic", side_effect=[0, 13, 22]):
            with self.assertRaises(TimeoutError):
                leg.receive()
        leg.ws.ping.assert_called_once()

    def test_http_retry(self):
        session, stop = Mock(), threading.Event()
        ok = Mock()
        session.post.side_effect = [engine.requests.ConnectionError(), engine.requests.Timeout(), ok]
        with patch.object(stop, "wait", return_value=False):
            self.assertIs(engine.post("dummy", "/test", {}, session=session, stop=stop), ok)
        self.assertEqual(session.post.call_count, 3)

    def test_permanent_failure_isolated(self):
        leg = engine.Leg(None, "", None, None, "zh", "Cherry", threading.Event(), Mock())
        leg.handshake = Mock(side_effect=engine.websocket.WebSocketBadStatusException("denied", 401))
        leg.connect()
        leg.handshake.assert_called_once()
        self.assertTrue(leg.stop.is_set())
        self.assertEqual([c.args[0] for c in leg.emit.call_args_list], ["partial", "error"])

    def test_stop_while_reconnecting(self):
        stop = threading.Event()
        leg = engine.Leg(None, "", None, None, "zh", "Cherry", stop, lambda *args: stop.set())
        leg.handshake = Mock(side_effect=ConnectionResetError())
        leg.connect()
        leg.handshake.assert_called_once()

    def test_captions(self):
        for lang, count in [("zh", 0), ("en", 1), ("yue", 1)]:
            stop = threading.Event()
            events = []
            leg = engine.Leg(None, "", None, None, "zh", "Cherry", stop, lambda *e: events.append(e))
            leg.ws = Mock()
            leg.ws.recv_data.side_effect = [(engine.websocket.ABNF.OPCODE_TEXT, engine.json.dumps({"type": "conversation.item.input_audio_transcription.completed",
                                                          "language": lang, "transcript": "hello"})), StopIteration]
            with self.assertRaises(StopIteration):
                leg.receive()
            self.assertIn(("line", "对方", "hello"), events)
            self.assertEqual(leg.jobs.qsize(), count)


if __name__ == "__main__":
    unittest.main()

