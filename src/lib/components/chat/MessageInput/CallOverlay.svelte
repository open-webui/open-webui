<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { config, settings, voiceCall, TTSWorker } from '$lib/stores';
	import { onMount, tick, getContext, onDestroy, createEventDispatcher } from 'svelte';

	const dispatch = createEventDispatcher();

	import { blobToFile } from '$lib/utils';
	import { generateEmoji } from '$lib/apis';
	import { synthesizeOpenAISpeech, transcribeAudio } from '$lib/apis/audio';

	import { toast } from 'svelte-sonner';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import VideoInputMenu from './CallOverlay/VideoInputMenu.svelte';
	import MinimizeButton from './CallOverlay/MinimizeButton.svelte';
	import { KokoroWorker } from '$lib/workers/KokoroWorker';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import type { RealtimeCall } from '$lib/utils/realtime';
	import VoiceAvatar from './CallOverlay/VoiceAvatar.svelte';
	import type { AvatarAnimationCommand } from '$lib/utils/voice-avatar';
	import { getChatContext } from '$lib/components/chat/context';

	const { models } = getChatContext();

	const i18n: any = getContext('i18n');

	export let eventTarget: EventTarget;
	export let submitPrompt: Function;
	export let stopResponse: Function;
	export let files;
	export let chatId;
	export let modelId;
	export let chatStreaming = false;
	export let bridge: RealtimeCall | undefined = undefined;
	/** Show the call as one row: a small picture, the status, mute and end. */
	export let minimized = false;
	/** Bound by the window: the least height, in pixels, that the full layout fits in. */
	export let minHeight = 184;
	/** Bound by the window: whether the call shows an avatar, in any layout. */
	export let hasAvatar = false;
	/** Bound by the window: the avatar is shown by itself, with the controls over it on hover. */
	export let windowless = false;
	/** Keeps tooltips and menus above the window the call is in. */
	export let overlayZIndex = 9999;

	let model = null;

	let loading = false;
	let confirmed = false;
	let interrupted = false;
	let assistantSpeaking = false;
	let muted = false;

	let emoji = null;
	let camera = false;
	let cameraStream: MediaStream | null = null;

	let rmsLevel = 0;
	let hasStartedSpeaking = false;
	let mediaRecorder;
	let audioStream = null;
	let audioContext: AudioContext | undefined;
	let audioChunks = [];
	let destroyed = false;
	let avatarView: VoiceAvatar | undefined;
	let failedAvatar = '';
	let readyAvatar = '';
	let avatarSpeaking = false;
	let outputLevel = 0;
	let callAudioElement: HTMLAudioElement;
	let playbackContext: AudioContext | undefined;
	let playbackSource: MediaElementAudioSourceNode | undefined;
	let playbackAnalyser: AnalyserNode | undefined;
	let playbackFrame = 0;
	$: avatar = ($models ?? []).find((m) => m.id === modelId)?.info?.meta?.voice_avatar;
	$: showAvatar = !!avatar?.file_id && failedAvatar !== avatar.file_id;
	$: hasAvatar = showAvatar;
	$: windowless = showAvatar && !camera && !minimized;
	$: minHeight = camera ? 320 : 184;
	$: controlClass = `flex size-8 shrink-0 cursor-pointer items-center justify-center text-base-500 outline-none transition-colors hover:bg-base-100 hover:text-base-800 focus-visible:ring-2 focus-visible:ring-base-300 dark:text-base-400 dark:hover:bg-base-800 dark:hover:text-base-100 dark:focus-visible:ring-base-600 ${minimized || windowless ? 'rounded-full' : 'rounded-lg'}`;
	$: loudness = [1, 2, 4].filter((threshold) => rmsLevel * 100 > threshold).length;
	// The picture grows with the space it is in (cqmin), and with the caller's voice.
	const pictureSize = (share: number) => `calc(min(100cqmin, 20rem) * ${share})`;
	$: emojiSize = minimized
		? `${[1.25, 1.375, 1.5, 1.625][loudness]}rem`
		: pictureSize([0.6, 0.65, 0.7, 0.75][loudness]);
	$: imageSize = minimized
		? `${[1.625, 1.75, 1.875, 2][loudness]}rem`
		: pictureSize([0.6, 0.65, 0.7, 0.75][loudness]);
	$: spinnerSize = minimized ? '1.5rem' : pictureSize(0.6);
	$: if (camera) {
		avatarView?.cancelAnimation();
		readyAvatar = '';
	}

	const resetAvatarPlayback = () => {
		cancelAnimationFrame(playbackFrame);
		playbackFrame = 0;
		avatarSpeaking = false;
		outputLevel = 0;
	};
	const cancelAvatarAnimation = () => {
		interrupted = true;
		avatarView?.cancelAnimation();
	};
	const playAvatarAnimation = (event: Event) => {
		const command = (event as CustomEvent<AvatarAnimationCommand>).detail;
		if (interrupted || command.messageId !== currentMessageId) {
			command.result = { status: 'cancelled' };
		} else if (
			!destroyed &&
			$voiceCall &&
			showAvatar &&
			!camera &&
			readyAvatar === avatar?.file_id
		) {
			command.result = { status: avatarView?.playAnimation(command.name) ?? 'unavailable' };
		}
	};

	const analysePlayback = async (audio: HTMLAudioElement) => {
		resetAvatarPlayback();
		avatarSpeaking = true;
		if (!showAvatar) return;
		try {
			if (!playbackContext) {
				playbackContext = new AudioContext();
				playbackAnalyser = playbackContext.createAnalyser();
				playbackAnalyser.fftSize = 256;
			}
			await playbackContext.resume();
			if (destroyed || audio.paused || audio.ended || playbackContext.state !== 'running') return;
			if (!playbackSource) {
				playbackSource = playbackContext.createMediaElementSource(audio);
				playbackSource.connect(playbackAnalyser!);
				playbackAnalyser!.connect(playbackContext.destination);
			}
			cancelAnimationFrame(playbackFrame);
			const samples = new Float32Array(playbackAnalyser!.fftSize);
			const sample = () => {
				if (destroyed || audio.paused || audio.ended) {
					resetAvatarPlayback();
					return;
				}
				playbackAnalyser!.getFloatTimeDomainData(samples);
				outputLevel = Math.sqrt(
					samples.reduce((sum, value) => sum + value * value, 0) / samples.length
				);
				playbackFrame = requestAnimationFrame(sample);
			};
			sample();
		} catch (error) {
			console.error('Could not analyse avatar playback:', error);
			outputLevel = 0;
		}
	};

	let videoInputDevices = [];
	let selectedVideoInputDeviceId: string | null = null;

	$: if (bridge) {
		assistantSpeaking = bridge.speaking;
		muted = bridge.muted;
		loading = bridge.connecting || (bridge.working && !bridge.speaking);
		model = ($models ?? []).find((m) => m.id === modelId);
	}

	const getVideoInputDevices = async () => {
		const devices = await navigator.mediaDevices.enumerateDevices();
		videoInputDevices = devices.filter((device) => device.kind === 'videoinput');

		if (!!navigator.mediaDevices.getDisplayMedia) {
			videoInputDevices = [
				...videoInputDevices,
				{
					deviceId: 'screen',
					label: ''
				}
			];
		}

		console.log(videoInputDevices);
		if (selectedVideoInputDeviceId === null && videoInputDevices.length > 0) {
			const savedDeviceId = localStorage.getItem('selectedVideoInputDeviceId');
			if (savedDeviceId && videoInputDevices.some((d) => d.deviceId === savedDeviceId)) {
				selectedVideoInputDeviceId = savedDeviceId;
			} else {
				selectedVideoInputDeviceId = videoInputDevices[0].deviceId;
			}
		}
	};

	const stopTracks = (stream: MediaStream | null) =>
		stream?.getTracks().forEach((track) => track.stop());

	const startCamera = async () => {
		// Devices can only be listed once the camera is allowed. This stream is not shown.
		stopTracks(await navigator.mediaDevices.getUserMedia({ video: true }));
		if (destroyed) return;
		await getVideoInputDevices();

		if (cameraStream === null) {
			camera = true;
			await tick();
			try {
				await startVideoStream();
			} catch (err) {
				console.error('Error accessing webcam: ', err);
			}
		}
	};

	const startVideoStream = async () => {
		const video = document.getElementById('camera-feed');
		if (video) {
			let stream: MediaStream;
			if (selectedVideoInputDeviceId === 'screen') {
				stream = await navigator.mediaDevices.getDisplayMedia({
					video: {
						cursor: 'always'
					},
					audio: false
				});
			} else {
				stream = await navigator.mediaDevices.getUserMedia({
					video: {
						deviceId: selectedVideoInputDeviceId ? { exact: selectedVideoInputDeviceId } : undefined
					}
				});
			}

			// The camera can be stopped, or the call end, while the browser asks for permission.
			if (destroyed || !camera) {
				stopTracks(stream);
				return;
			}
			stopTracks(cameraStream);
			cameraStream = stream;

			if (cameraStream) {
				await getVideoInputDevices();
				video.srcObject = cameraStream;
				await video.play();
			}
		}
	};

	const stopVideoStream = async () => {
		stopTracks(cameraStream);
		cameraStream = null;
	};

	const takeScreenshot = () => {
		const video = document.getElementById('camera-feed');
		const canvas = document.getElementById('camera-canvas');

		if (!canvas) {
			return;
		}

		const context = canvas.getContext('2d');

		// Make the canvas match the video dimensions
		canvas.width = video.videoWidth;
		canvas.height = video.videoHeight;

		// Draw the image from the video onto the canvas
		context.drawImage(video, 0, 0, video.videoWidth, video.videoHeight);

		// Convert the canvas to a data base64 URL and console log it
		const dataURL = canvas.toDataURL('image/png');
		console.log(dataURL);

		return dataURL;
	};

	const stopCamera = async () => {
		await stopVideoStream();
		camera = false;
	};

	const MIN_DECIBELS = -55;
	// Speech is only noticed once it has begun, so it is recorded this many seconds late.
	const PRE_ROLL = 0.5;
	const VISUALIZER_BUFFER_LENGTH = 300;

	const transcribeHandler = async (audioBlob) => {
		// Create a blob from the audio chunks
		if (!audioBlob || audioBlob.size < 100) {
			console.log('Audio blob too small or empty, skipping transcription');
			return;
		}

		await tick();
		const ext = audioBlob.type.startsWith('audio/')
			? audioBlob.type.split('/')[1].split(';')[0] || 'webm'
			: 'webm';
		const file = blobToFile(audioBlob, `recording.${ext}`);

		const res = await transcribeAudio(
			getAccessToken(),
			file,
			$settings?.audio?.stt?.language
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			console.log(res.text);

			// The call can end, or the chat change, while the audio is transcribed.
			if (res.text !== '' && !destroyed) {
				const _responses = await submitPrompt(res.text, { _raw: true });
				console.log(_responses);
			}
		}
	};

	const stopRecordingCallback = async (_continue = true) => {
		if ($voiceCall && !destroyed) {
			console.log('%c%s', 'color: red; font-size: 20px;', '🚨 stopRecordingCallback 🚨');

			// deep copy the audioChunks array
			const _audioChunks = audioChunks.slice(0);
			const mimeType = _audioChunks[0]?.type || mediaRecorder?.mimeType || 'audio/webm';

			audioChunks = [];
			mediaRecorder = false;

			if (_continue) {
				startRecording();
			}

			if (confirmed) {
				loading = true;
				emoji = null;

				if (cameraStream) {
					const imageUrl = takeScreenshot();

					files = [
						{
							type: 'image',
							url: imageUrl
						}
					];
				}

				const audioBlob = new Blob(_audioChunks, { type: mimeType });
				await transcribeHandler(audioBlob);

				confirmed = false;
				loading = false;
			}
		} else {
			audioChunks = [];
			mediaRecorder = false;

			if (audioStream) {
				const tracks = audioStream.getTracks();
				tracks.forEach((track) => track.stop());
			}
			audioStream = null;
		}
	};

	const startRecording = async () => {
		if ($voiceCall && !destroyed) {
			if (!audioStream) {
				audioStream = await navigator.mediaDevices.getUserMedia({
					audio: {
						echoCancellation: true,
						noiseSuppression: true,
						autoGainControl: true
					}
				});
				// The call can end while the browser asks for permission.
				if (!$voiceCall || destroyed) {
					stopTracks(audioStream);
					audioStream = null;
					return;
				}
			}

			const mimeType = [
				'audio/webm; codecs=opus',
				'audio/webm',
				'audio/ogg; codecs=opus',
				'audio/mp4',
				'audio/wav'
			].find((type) => MediaRecorder.isTypeSupported(type));

			// hardware track muting disabled to prevent backend translation errors with malformed WebM files
			mediaRecorder = new MediaRecorder(
				analyseAudio(audioStream),
				mimeType ? { mimeType } : undefined
			);

			mediaRecorder.onstart = () => {
				console.log('Recording started');
				audioChunks = [];
			};

			mediaRecorder.ondataavailable = (event) => {
				if (hasStartedSpeaking) {
					audioChunks.push(event.data);
				}
			};

			mediaRecorder.onstop = (e) => {
				console.log('Recording stopped', audioStream, e);
				stopRecordingCallback();
			};
		}
	};

	// Chrome on Android caps open audio outputs at 10.
	const closeAudioContext = () => {
		void audioContext?.close();
		audioContext = undefined;
	};

	const stopAudioStream = async () => {
		try {
			if (mediaRecorder) {
				mediaRecorder.stop();
			}
		} catch (error) {
			console.log('Error stopping audio stream:', error);
		}

		closeAudioContext();

		if (!audioStream) return;

		audioStream.getAudioTracks().forEach(function (track) {
			track.stop();
		});

		audioStream = null;
	};

	// Function to calculate the RMS level from time domain data
	const calculateRMS = (data: Uint8Array) => {
		let sumSquares = 0;
		for (let i = 0; i < data.length; i++) {
			const normalizedValue = (data[i] - 128) / 128; // Normalize the data
			sumSquares += normalizedValue * normalizedValue;
		}
		return Math.sqrt(sumSquares / data.length);
	};

	/** Listens for speech in the stream, and returns the stream to record it from. */
	const analyseAudio = (stream) => {
		closeAudioContext();
		audioContext = new AudioContext();
		const audioStreamSource = audioContext.createMediaStreamSource(stream);

		const analyser = audioContext.createAnalyser();
		analyser.minDecibels = MIN_DECIBELS;
		audioStreamSource.connect(analyser);

		const gate = audioContext.createGain();
		const delay = audioContext.createDelay(PRE_ROLL);
		delay.delayTime.value = PRE_ROLL;
		const recording = audioContext.createMediaStreamDestination();
		audioStreamSource.connect(gate).connect(delay).connect(recording);

		const bufferLength = analyser.frequencyBinCount;

		const domainData = new Uint8Array(bufferLength);
		const timeDomainData = new Uint8Array(analyser.fftSize);

		let lastSoundTime = Date.now();
		hasStartedSpeaking = false;

		console.log('🔊 Sound detection started', lastSoundTime, hasStartedSpeaking);

		const detectSound = () => {
			const processFrame = () => {
				// A restarted recording has its own context and loop.
				if (!mediaRecorder || !$voiceCall || analyser.context !== audioContext) {
					return;
				}

				const suppressed = muted || (assistantSpeaking && !($settings?.voiceInterruption ?? false));
				gate.gain.value = suppressed ? 0 : 1;
				if (suppressed) {
					// Suppress mic input when muted or when assistant is speaking without interruption enabled
					analyser.maxDecibels = 0;
					analyser.minDecibels = -1;
				} else {
					analyser.minDecibels = MIN_DECIBELS;
					analyser.maxDecibels = -30;
				}

				analyser.getByteTimeDomainData(timeDomainData);
				analyser.getByteFrequencyData(domainData);

				// Calculate RMS level from time domain data
				rmsLevel = calculateRMS(timeDomainData);

				if (suppressed) {
					rmsLevel = 0;
				}

				// Check if initial speech/noise has started
				const hasSound = domainData.some((value) => value > 0);
				if (hasSound) {
					// Big red text
					console.log('%c%s', 'color: red; font-size: 20px;', '🔊 Sound detected');
					if (mediaRecorder && mediaRecorder.state !== 'recording') {
						mediaRecorder.start();
					}

					if (!hasStartedSpeaking) {
						hasStartedSpeaking = true;
						stopAllAudio();
					}

					lastSoundTime = Date.now();
				}

				// Start silence detection only after initial speech/noise has been detected
				if (hasStartedSpeaking) {
					if (Date.now() - lastSoundTime > 2000) {
						confirmed = true;

						if (mediaRecorder) {
							console.log('%c%s', 'color: red; font-size: 20px;', '🔇 Silence detected');
							mediaRecorder.stop();
							return;
						}
					}
				}

				window.requestAnimationFrame(processFrame);
			};

			window.requestAnimationFrame(processFrame);
		};

		detectSound();
		return recording.stream;
	};

	let finishedMessages = {};
	let failedMessages: Record<string, boolean> = {};
	let currentMessageId = '';
	let currentUtterance: SpeechSynthesisUtterance | null = null;

	// Get voice: model-specific > user settings > config default
	const getVoiceId = () => {
		// Check for model-specific TTS voice first
		if (model?.info?.meta?.tts?.voice) {
			return model.info.meta.tts.voice;
		}
		// Fall back to user settings or config default
		if ($settings?.audio?.tts?.defaultVoice === $config.audio.tts.voice) {
			return $settings?.audio?.tts?.voice ?? $config?.audio?.tts?.voice;
		}
		return $config?.audio?.tts?.voice;
	};

	const speakSpeechSynthesisHandler = (content) => {
		if (!$voiceCall) return Promise.resolve();
		const signal = audioAbortController.signal;
		return new Promise<void>((resolve) => {
			let utterance: SpeechSynthesisUtterance | null = null;
			const finish = () => {
				clearInterval(getVoicesLoop);
				signal.removeEventListener('abort', finish);
				if (currentUtterance === utterance) {
					resetAvatarPlayback();
					currentUtterance = null;
				}
				resolve();
			};
			const getVoicesLoop = setInterval(() => {
				const voices = speechSynthesis.getVoices();
				if (!voices.length) return;
				clearInterval(getVoicesLoop);
				utterance = new SpeechSynthesisUtterance(content);
				currentUtterance = utterance;
				utterance.rate = $settings.audio?.tts?.playbackRate ?? 1;
				const voice = voices.find((v) => v.voiceURI === getVoiceId());
				if (voice) utterance.voice = voice;
				utterance.onstart = utterance.onresume = () => {
					if (currentUtterance === utterance && !signal.aborted) avatarSpeaking = true;
				};
				utterance.onpause = () => {
					if (currentUtterance === utterance) resetAvatarPlayback();
				};
				utterance.onend = utterance.onerror = finish;
				speechSynthesis.speak(utterance);
			}, 100);
			signal.addEventListener('abort', finish, { once: true });
			if (signal.aborted) finish();
		});
	};

	const playAudio = (audio: HTMLAudioElement) => {
		if ($voiceCall) {
			return new Promise((resolve) => {
				const audioElement = callAudioElement;
				const { signal } = audioAbortController;
				if (!audioElement || signal.aborted) {
					resolve(null);
					return;
				}

				let settled = false;
				const finish = async (e: Event | Error | null = null) => {
					if (settled) {
						return;
					}

					settled = true;
					signal.removeEventListener('abort', finish);
					resetAvatarPlayback();
					audioElement.onplaying = null;
					audioElement.onwaiting = null;
					audioElement.onended = null;
					audioElement.onerror = null;
					audioElement.onpause = null;

					await new Promise((r) => setTimeout(r, 100));
					resolve(e);
				};
				signal.addEventListener('abort', finish, { once: true });

				audioElement.src = audio.src;
				// stopAllAudio mutes it; unmuting after play() outside a gesture makes WebKit pause it
				audioElement.muted = false;
				audioElement.playbackRate = $settings.audio?.tts?.playbackRate ?? 1;
				audioElement.onplaying = () => analysePlayback(audioElement);
				audioElement.onwaiting = resetAvatarPlayback;
				audioElement.onended = finish;
				audioElement.onerror = () => finish();
				audioElement.onpause = finish;

				audioElement.play().catch((error) => {
					console.error(error);
					finish(error);
				});
			});
		} else {
			return Promise.resolve();
		}
	};

	const stopAllAudio = async (stopChat = true) => {
		if (bridge) return bridge.stopSpeaking();
		assistantSpeaking = false;
		resetAvatarPlayback();
		cancelAvatarAnimation();
		const utterance = currentUtterance;
		audioAbortController.abort();

		if (stopChat && chatStreaming) {
			stopResponse();
		}

		if (utterance) {
			speechSynthesis.cancel();
			currentUtterance = null;
		}

		const audioElement = callAudioElement;
		if (audioElement) {
			audioElement.muted = true;
			audioElement.pause();
			audioElement.currentTime = 0;
		}
		clearAudioCache();
	};

	let audioAbortController = new AbortController();

	// Audio cache map where key is the content and value is the Audio object.
	const audioCache = new Map();
	const emojiCache = new Map();

	const clearAudioCache = () => {
		if (callAudioElement) {
			callAudioElement.removeAttribute('src');
			callAudioElement.load();
		}
		for (const audio of audioCache.values()) {
			if (audio instanceof HTMLAudioElement && audio.src) {
				const src = audio.src;
				audio.removeAttribute('src');
				audio.load();
				URL.revokeObjectURL(src);
			}
		}
		audioCache.clear();
	};

	const fetchAudio = async (content) => {
		const { signal } = audioAbortController;
		if (destroyed || signal.aborted) return;
		const id = currentMessageId;
		const isStale = () => destroyed || signal.aborted || audioCache.has(content);

		if (!audioCache.has(content) && !failedMessages[id]) {
			try {
				// Set the emoji for the content if needed
				if ($settings?.showEmojiInCall ?? false) {
					const emoji = await generateEmoji(getAccessToken(), modelId, content, chatId).catch(
						(error) => {
							console.error(error);
							return null;
						}
					);
					if (isStale()) return;
					if (emoji) {
						emojiCache.set(content, emoji);
					}
				}

				if ($settings.audio?.tts?.engine === 'browser-kokoro') {
					const url = await $TTSWorker
						.generate({
							text: content,
							voice: getVoiceId()
						})
						.catch((error) => {
							console.error(error);
							toast.error(`${error}`);
						});

					if (isStale()) {
						if (url) URL.revokeObjectURL(url);
						return;
					}
					if (url) {
						audioCache.set(content, new Audio(url));
					}
				} else if ($config.audio.tts.engine !== '') {
					const res = await synthesizeOpenAISpeech(getAccessToken(), getVoiceId(), content).catch(
						(error) => {
							console.error(error);
							if (!failedMessages[id]) {
								failedMessages[id] = true;
								toast.error(`${error}`);
							}
							return null;
						}
					);

					if (isStale()) return;

					if (res) {
						const blob = await res.blob();
						if (isStale()) return;
						const blobUrl = URL.createObjectURL(blob);
						audioCache.set(content, new Audio(blobUrl));
					}
				} else {
					audioCache.set(content, true);
				}
			} catch (error) {
				console.error('Error synthesizing speech:', error);
			}

			if (!audioCache.has(content)) {
				failedMessages[id] = true;
			}
		}

		return audioCache.get(content);
	};

	let messages = {};

	const monitorAndPlayAudio = async (id, signal) => {
		while (!signal.aborted) {
			if (messages[id] && messages[id].length > 0) {
				// Retrieve the next content string from the queue
				const content = messages[id].shift(); // Dequeues the content for playing

				if (audioCache.has(content)) {
					// If content is available in the cache, play it

					// Set the emoji for the content if available
					if (($settings?.showEmojiInCall ?? false) && emojiCache.has(content)) {
						emoji = emojiCache.get(content);
					} else {
						emoji = null;
					}

					if ($settings.audio?.tts?.engine === 'browser-kokoro' || !!$config?.audio?.tts?.engine) {
						try {
							console.log(
								'%c%s',
								'color: red; font-size: 20px;',
								`Playing audio for content: ${content}`
							);

							const audio = audioCache.get(content);
							await playAudio(audio); // Here ensure that playAudio is indeed correct method to execute
							console.log(`Played audio for content: ${content}`);
							await new Promise((resolve) => setTimeout(resolve, 200)); // Wait before retrying to reduce tight loop
						} catch (error) {
							console.error('Error playing audio:', error);
						}
					} else {
						await speakSpeechSynthesisHandler(content);
					}
				} else if (!failedMessages[id]) {
					// If not available in the cache, push it back to the queue and delay
					messages[id].unshift(content); // Re-queue the content at the start
					console.log(`Audio for "${content}" not yet available in the cache, re-queued...`);
					await new Promise((resolve) => setTimeout(resolve, 200)); // Wait before retrying to reduce tight loop
				}
			} else if (finishedMessages[id] && messages[id] && messages[id].length === 0) {
				// If the message is finished and there are no more messages to process, break the loop
				assistantSpeaking = false;
				audioAbortController.abort();
				clearAudioCache();
				break;
			} else {
				// No messages to process, sleep for a bit
				await new Promise((resolve) => setTimeout(resolve, 200));
			}
		}
		console.log(`Audio monitoring and playing stopped for message ID ${id}`);
	};

	const chatStartHandler = async (e) => {
		const { id } = e.detail;

		chatStreaming = true;

		if (currentMessageId !== id) {
			console.log(`Received chat start event for message ID ${id}`);

			void stopAllAudio(false);
			currentMessageId = id;
			interrupted = false;
			audioAbortController = new AbortController();

			assistantSpeaking = true;
			// Start monitoring and playing audio for the message ID
			monitorAndPlayAudio(id, audioAbortController.signal);
		}
	};

	const chatEventHandler = async (e) => {
		const { id, content } = e.detail;
		if (!currentMessageId) void chatStartHandler(e);
		// Collect assistant sentences only for the active message ID.

		if (currentMessageId === id) {
			console.log(`Received chat event for message ID ${id}: ${content}`);

			try {
				if (messages[id] === undefined) {
					messages[id] = [content];
				} else {
					messages[id].push(content);
				}

				console.log(content);

				fetchAudio(content);
			} catch (error) {
				console.error('Failed to fetch or play audio:', error);
			}
		}
	};

	const chatFinishHandler = async (e) => {
		const { id, content } = e.detail;
		// "content" here is the entire message from the assistant
		finishedMessages[id] = true;

		chatStreaming = false;
	};

	const toggleMute = () => {
		if (bridge) return bridge.mute();
		muted = !muted;
		if (muted && hasStartedSpeaking) {
			// Abort the ongoing recording so it doesn't accidentally send a partial sentence
			hasStartedSpeaking = false;
			confirmed = false;
			audioChunks = [];
			if (mediaRecorder && mediaRecorder.state === 'recording') {
				mediaRecorder.stop();
			}
		}
	};

	let wasAssistantSpeaking = false;
	$: if (!bridge) {
		if (assistantSpeaking && !wasAssistantSpeaking) {
			wasAssistantSpeaking = true;
		} else if (!assistantSpeaking && wasAssistantSpeaking) {
			wasAssistantSpeaking = false;
			// Auto unmute when AI finishes speaking
			if (muted) {
				muted = false;
			}
		}
	}

	const handleKeydown = (e: KeyboardEvent) => {
		// Only handle M key when not typing in an input/textarea
		if (
			(e.key === 'm' || e.key === 'M') &&
			$settings?.keyboardShortcuts !== false &&
			!e.repeat &&
			!e.metaKey &&
			!e.ctrlKey &&
			!e.altKey
		) {
			const target = e.target as HTMLElement;
			if (
				target.tagName !== 'INPUT' &&
				target.tagName !== 'TEXTAREA' &&
				!target.isContentEditable
			) {
				e.preventDefault();
				toggleMute();
			}
		}
	};

	onMount(() => {
		eventTarget.addEventListener('voice:play_animation', playAvatarAnimation);
		eventTarget.addEventListener('voice:cancel_animation', cancelAvatarAnimation);
		return () => {
			eventTarget.removeEventListener('voice:play_animation', playAvatarAnimation);
			eventTarget.removeEventListener('voice:cancel_animation', cancelAvatarAnimation);
		};
	});

	onMount(async () => {
		if (bridge) {
			document.addEventListener('keydown', handleKeydown);
			return;
		}
		model = ($models ?? []).find((m) => m.id === modelId);
		// Mounted mid-reply, so chat:start was missed.
		if (chatStreaming) assistantSpeaking = true;

		if ($settings.audio?.tts?.engine === 'browser-kokoro' && !$TTSWorker) {
			try {
				await TTSWorker.set(
					new KokoroWorker({
						dtype: $settings.audio?.tts?.engineConfig?.dtype ?? 'fp32'
					})
				);

				await $TTSWorker.init();
			} catch (error) {
				console.error(error);
				toast.error(`${error}`);
			}
		}

		startRecording();

		eventTarget.addEventListener('chat:start', chatStartHandler);
		eventTarget.addEventListener('chat', chatEventHandler);
		eventTarget.addEventListener('chat:finish', chatFinishHandler);

		document.addEventListener('keydown', handleKeydown);

		return async () => {
			await stopAllAudio();

			stopAudioStream();

			eventTarget.removeEventListener('chat:start', chatStartHandler);
			eventTarget.removeEventListener('chat', chatEventHandler);
			eventTarget.removeEventListener('chat:finish', chatFinishHandler);

			document.removeEventListener('keydown', handleKeydown);

			audioAbortController.abort();
			await tick();

			await stopAllAudio();

			await stopRecordingCallback(false);
			await stopCamera();
		};
	});

	onDestroy(async () => {
		if (bridge) {
			document.removeEventListener('keydown', handleKeydown);
			return;
		}
		destroyed = true;
		resetAvatarPlayback();
		playbackSource?.disconnect();
		playbackAnalyser?.disconnect();
		void playbackContext?.close();
		await stopAllAudio();
		await stopRecordingCallback(false);
		await stopCamera();

		await stopAudioStream();
		eventTarget.removeEventListener('chat:start', chatStartHandler);
		eventTarget.removeEventListener('chat', chatEventHandler);
		eventTarget.removeEventListener('chat:finish', chatFinishHandler);

		document.removeEventListener('keydown', handleKeydown);

		audioAbortController.abort();

		await tick();

		await stopAllAudio();
	});
</script>

{#if $voiceCall}
	<!-- A media element can only have one Web Audio source, even after its context closes. -->
	<audio bind:this={callAudioElement} class="hidden"></audio>
	<div
		class="flex w-full {minimized
			? 'items-center gap-2.5'
			: windowless
				? 'relative min-h-0 flex-auto flex-col'
				: 'min-h-0 flex-auto flex-col px-3 pb-3'}"
	>
		{#if windowless && muted}
			<div
				class="pointer-events-none absolute end-3 top-2 flex size-7 items-center justify-center rounded-full border border-base-100 bg-base-0/90 text-base-700 dark:border-base-800 dark:bg-base-850/90 dark:text-base-200"
				aria-hidden="true"
			>
				<svg
					class="size-4"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
				>
					<path
						stroke-linecap="round"
						stroke-linejoin="round"
						d="M12 15.75a3 3 0 0 0 3-3V4.5a3 3 0 0 0-6 0v8.25a3 3 0 0 0 3 3Zm-6-4.5v1.5a6 6 0 0 0 12 0v-1.5M12 18.75v3M9 21.75h6"
					/>
					<path stroke-linecap="round" d="m3 3 18 18" />
				</svg>
			</div>
		{/if}
		{#if camera && !minimized}
			<button
				type="button"
				class="flex justify-center items-center w-full h-20 min-h-20"
				on:click={() => {
					if (assistantSpeaking) {
						stopAllAudio();
					}
				}}
			>
				{#if emoji}
					<div
						class="  transition-all rounded-full"
						style="font-size:{rmsLevel * 100 > 4
							? '4.5'
							: rmsLevel * 100 > 2
								? '4.25'
								: rmsLevel * 100 > 1
									? '3.75'
									: '3.5'}rem;width: 100%; text-align:center;"
					>
						{emoji}
					</div>
				{:else if loading || assistantSpeaking}
					<svg
						class="size-12 text-base-900 dark:text-base-400"
						viewBox="0 0 24 24"
						fill="currentColor"
						xmlns="http://www.w3.org/2000/svg"
						><style>
							.spinner_qM83 {
								animation: spinner_8HQG 1.05s infinite;
							}
							.spinner_oXPr {
								animation-delay: 0.1s;
							}
							.spinner_ZTLf {
								animation-delay: 0.2s;
							}
							@keyframes spinner_8HQG {
								0%,
								57.14% {
									animation-timing-function: cubic-bezier(0.33, 0.66, 0.66, 1);
									transform: translate(0);
								}
								28.57% {
									animation-timing-function: cubic-bezier(0.33, 0, 0.66, 0.33);
									transform: translateY(-6px);
								}
								100% {
									transform: translate(0);
								}
							}
						</style><circle class="spinner_qM83" cx="4" cy="12" r="3" /><circle
							class="spinner_qM83 spinner_oXPr"
							cx="12"
							cy="12"
							r="3"
						/><circle class="spinner_qM83 spinner_ZTLf" cx="20" cy="12" r="3" /></svg
					>
				{:else}
					<div
						class=" {rmsLevel * 100 > 4
							? ' size-[4.5rem]'
							: rmsLevel * 100 > 2
								? ' size-16'
								: rmsLevel * 100 > 1
									? 'size-14'
									: 'size-12'}  transition-all rounded-[25%] bg-cover bg-center bg-no-repeat"
						style={`background-image: url("${WEBUI_API_BASE_URL}/models/model/profile/image?id=${encodeURIComponent(model?.id)}&lang=${$i18n.language}&voice=true&v=${model?.info?.updated_at}");`}
					/>
				{/if}
				<!-- navbar -->
			</button>
		{/if}

		<div
			class="flex items-center justify-center {minimized
				? 'size-8 shrink-0'
				: camera
					? 'mb-3 aspect-[4/3] min-h-24 w-full flex-auto'
					: showAvatar
						? 'min-h-24 w-full flex-[1_1_18rem]'
						: 'min-h-24 w-full flex-[1_1_10rem] [container-type:size]'}"
		>
			{#if !camera}
				<button
					type="button"
					class={showAvatar ? 'relative flex size-full items-center justify-center' : ''}
					aria-label={assistantSpeaking ? $i18n.t('Stop speaking') : $i18n.t('Voice call')}
					on:click={() => {
						if (assistantSpeaking) {
							stopAllAudio();
						}
					}}
				>
					{#if showAvatar && avatar}
						{@const selectedAvatar = avatar}
						{#key selectedAvatar.file_id}
							<div
								class="absolute inset-0"
								class:invisible={readyAvatar !== selectedAvatar.file_id}
							>
								<VoiceAvatar
									bind:this={avatarView}
									config={selectedAvatar}
									speaking={avatarSpeaking}
									listening={hasStartedSpeaking && !muted && !avatarSpeaking}
									level={outputLevel}
									active={!destroyed && $voiceCall}
									on:ready={() => {
										readyAvatar = selectedAvatar.file_id;
									}}
									on:error={() => {
										failedAvatar = selectedAvatar.file_id;
									}}
								/>
							</div>
						{/key}
					{/if}
					{#if showAvatar && readyAvatar !== avatar?.file_id}
						<div class="absolute inset-0 grid place-items-center" role="status">
							<Spinner className="size-6 text-base-400 dark:text-base-500" />
							<span class="sr-only">{$i18n.t('Loading avatar...')}</span>
						</div>
					{:else if !showAvatar}
						{#if emoji}
							<div
								class="  transition-all rounded-full"
								style="font-size:{emojiSize};width:100%;text-align:center;"
							>
								{emoji}
							</div>
						{:else if loading || assistantSpeaking}
							<svg
								class="text-base-900 dark:text-base-400"
								style:width={spinnerSize}
								style:height={spinnerSize}
								viewBox="0 0 24 24"
								fill="currentColor"
								xmlns="http://www.w3.org/2000/svg"
								><style>
									.spinner_qM83 {
										animation: spinner_8HQG 1.05s infinite;
									}
									.spinner_oXPr {
										animation-delay: 0.1s;
									}
									.spinner_ZTLf {
										animation-delay: 0.2s;
									}
									@keyframes spinner_8HQG {
										0%,
										57.14% {
											animation-timing-function: cubic-bezier(0.33, 0.66, 0.66, 1);
											transform: translate(0);
										}
										28.57% {
											animation-timing-function: cubic-bezier(0.33, 0, 0.66, 0.33);
											transform: translateY(-6px);
										}
										100% {
											transform: translate(0);
										}
									}
								</style><circle class="spinner_qM83" cx="4" cy="12" r="3" /><circle
									class="spinner_qM83 spinner_oXPr"
									cx="12"
									cy="12"
									r="3"
								/><circle class="spinner_qM83 spinner_ZTLf" cx="20" cy="12" r="3" /></svg
							>
						{:else}
							<div
								class="transition-all bg-cover bg-center bg-no-repeat {minimized
									? 'rounded-full'
									: 'rounded-[25%]'}"
								style={`width: ${imageSize}; height: ${imageSize}; background-image: url("${WEBUI_API_BASE_URL}/models/model/profile/image?id=${encodeURIComponent(model?.id)}&lang=${$i18n.language}&voice=true&v=${model?.info?.updated_at}");`}
							/>
						{/if}
					{/if}
				</button>
			{:else}
				<div class="relative size-full">
					<!-- svelte-ignore a11y-media-has-caption -->
					<video
						id="camera-feed"
						autoplay
						class="absolute inset-0 size-full object-center {minimized
							? 'rounded-full'
							: 'rounded-xl'} {selectedVideoInputDeviceId === 'screen' && !minimized
							? 'object-contain'
							: 'object-cover'}"
						playsinline
					/>

					<canvas id="camera-canvas" style="display:none;" />

					<div class="absolute top-2 start-2" class:hidden={minimized}>
						<button
							type="button"
							aria-label={$i18n.t('Stop camera')}
							title={$i18n.t('Stop camera')}
							class="flex size-7 cursor-pointer items-center justify-center rounded-lg bg-base-1000/40 text-white outline-none backdrop-blur-md transition-colors hover:bg-base-1000/60 focus-visible:ring-2 focus-visible:ring-white/70"
							on:click={stopCamera}
						>
							<svg
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="1.75"
								stroke-linecap="round"
								class="size-4"
								aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg
							>
						</button>
					</div>
				</div>
			{/if}
		</div>

		<div
			class="flex min-w-0 items-center justify-between gap-2 {minimized
				? 'flex-1'
				: windowless
					? ''
					: 'w-full shrink-0 ps-1'}"
		>
			<div
				class="z-10 text-[0.8125rem] font-normal {!windowless
					? 'line-clamp-1'
					: bridge?.connecting || bridge?.approval
						? 'absolute bottom-14 left-1/2 -translate-x-1/2 rounded-full border border-base-100 bg-base-0/90 px-2.5 py-1 whitespace-nowrap dark:border-base-800 dark:bg-base-850/90'
						: 'sr-only'}"
				role="status"
				aria-live="polite"
			>
				<button
					type="button"
					tabindex={windowless ? -1 : undefined}
					on:click={() => {
						if (assistantSpeaking) {
							stopAllAudio();
						}
					}}
				>
					{#if bridge?.connecting}
						{$i18n.t('Connecting')}
					{:else if bridge?.approval}
						{$i18n.t('Waiting for approval')}
					{:else if loading}
						{$i18n.t('Thinking...')}
					{:else if muted}
						{$i18n.t('Muted')}
					{:else if assistantSpeaking}
						{$i18n.t('Tap to interrupt')}
					{:else}
						{$i18n.t('Listening...')}
					{/if}
				</button>
			</div>

			<div
				class="z-10 flex shrink-0 items-center gap-0.5 {windowless
					? 'call-chrome absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full border border-base-100 bg-base-0/90 p-1 shadow-sm backdrop-blur-xl dark:border-base-800 dark:bg-base-850/90'
					: ''}"
			>
				{#if minimized}
					<!-- The camera's controls are in the full window. -->
				{:else if camera}
					<VideoInputMenu
						zIndex={overlayZIndex}
						devices={videoInputDevices.map((device) =>
							device.deviceId === 'screen' ? { ...device, label: $i18n.t('Screen Share') } : device
						)}
						on:change={async (e) => {
							console.log(e.detail);
							selectedVideoInputDeviceId = e.detail;
							localStorage.setItem('selectedVideoInputDeviceId', e.detail);
							await stopVideoStream();
							await startVideoStream();
						}}
					>
						<button aria-label={$i18n.t('Switch camera')} class={controlClass} type="button">
							<svg
								xmlns="http://www.w3.org/2000/svg"
								viewBox="0 0 20 20"
								fill="currentColor"
								class="size-4"
							>
								<path
									fill-rule="evenodd"
									d="M15.312 11.424a5.5 5.5 0 0 1-9.201 2.466l-.312-.311h2.433a.75.75 0 0 0 0-1.5H3.989a.75.75 0 0 0-.75.75v4.242a.75.75 0 0 0 1.5 0v-2.43l.31.31a7 7 0 0 0 11.712-3.138.75.75 0 0 0-1.449-.39Zm1.23-3.723a.75.75 0 0 0 .219-.53V2.929a.75.75 0 0 0-1.5 0V5.36l-.31-.31A7 7 0 0 0 3.239 8.188a.75.75 0 1 0 1.448.389A5.5 5.5 0 0 1 13.89 6.11l.311.31h-2.432a.75.75 0 0 0 0 1.5h4.243a.75.75 0 0 0 .53-.219Z"
									clip-rule="evenodd"
								/>
							</svg>
						</button>
					</VideoInputMenu>
				{:else if !bridge}
					<Tooltip content={$i18n.t('Camera')} tippyOptions={{ zIndex: overlayZIndex }}>
						<button
							aria-label={$i18n.t('Camera')}
							class={controlClass}
							type="button"
							on:click={startCamera}
						>
							<svg
								xmlns="http://www.w3.org/2000/svg"
								fill="none"
								viewBox="0 0 24 24"
								stroke-width="1.5"
								stroke="currentColor"
								class="size-4"
							>
								<path
									stroke-linecap="round"
									stroke-linejoin="round"
									d="M6.827 6.175A2.31 2.31 0 0 1 5.186 7.23c-.38.054-.757.112-1.134.175C2.999 7.58 2.25 8.507 2.25 9.574V18a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9.574c0-1.067-.75-1.994-1.802-2.169a47.865 47.865 0 0 0-1.134-.175 2.31 2.31 0 0 1-1.64-1.055l-.822-1.316a2.192 2.192 0 0 0-1.736-1.039 48.774 48.774 0 0 0-5.232 0 2.192 2.192 0 0 0-1.736 1.039l-.821 1.316Z"
								/>
								<path
									stroke-linecap="round"
									stroke-linejoin="round"
									d="M16.5 12.75a4.5 4.5 0 1 1-9 0 4.5 4.5 0 0 1 9 0ZM18.75 10.5h.008v.008h-.008V10.5Z"
								/>
							</svg>
						</button>
					</Tooltip>
				{/if}

				<Tooltip
					content={muted ? $i18n.t('Unmute') + ' (M)' : $i18n.t('Mute') + ' (M)'}
					tippyOptions={{ zIndex: overlayZIndex }}
				>
					<button
						class="{controlClass} {muted
							? 'bg-base-100 text-base-900 dark:bg-base-800 dark:text-base-50'
							: ''}"
						aria-pressed={muted}
						type="button"
						aria-label={muted ? $i18n.t('Unmute') : $i18n.t('Mute')}
						on:click={toggleMute}
					>
						{#if muted}
							<!-- Mic Off icon -->
							<svg
								xmlns="http://www.w3.org/2000/svg"
								fill="none"
								viewBox="0 0 24 24"
								stroke-width="1.5"
								stroke="currentColor"
								class="size-4"
							>
								<path
									stroke-linecap="round"
									stroke-linejoin="round"
									d="M12 18.75a6 6 0 0 0 6-6v-1.5m-6 7.5a6 6 0 0 1-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 0 1-3-3V4.5a3 3 0 1 1 6 0v8.25a3 3 0 0 1-3 3Z"
								/>
								<line
									x1="3"
									y1="3"
									x2="21"
									y2="21"
									stroke="currentColor"
									stroke-width="1.5"
									stroke-linecap="round"
								/>
							</svg>
						{:else}
							<!-- Mic On icon -->
							<svg
								xmlns="http://www.w3.org/2000/svg"
								fill="none"
								viewBox="0 0 24 24"
								stroke-width="1.5"
								stroke="currentColor"
								class="size-4"
							>
								<path
									stroke-linecap="round"
									stroke-linejoin="round"
									d="M12 18.75a6 6 0 0 0 6-6v-1.5m-6 7.5a6 6 0 0 1-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 0 1-3-3V4.5a3 3 0 1 1 6 0v8.25a3 3 0 0 1-3 3Z"
								/>
							</svg>
						{/if}
					</button>
				</Tooltip>

				{#if bridge?.working}
					<Tooltip content={$i18n.t('Stop')} tippyOptions={{ zIndex: overlayZIndex }}>
						<button
							type="button"
							aria-label={$i18n.t('Stop')}
							class={controlClass}
							on:click={() => bridge?.stopBackend()}
						>
							<svg class="size-4" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
								<rect x="4" y="4" width="12" height="12" rx="2" />
							</svg>
						</button>
					</Tooltip>
				{/if}

				<button
					aria-label={$i18n.t('End call')}
					title={$i18n.t('End call')}
					class={controlClass}
					on:click={async () => {
						if (bridge) bridge.end();
						else {
							await stopAudioStream();
							await stopVideoStream();
						}

						voiceCall.set(false);
						dispatch('close');
					}}
					type="button"
				>
					<svg
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="1.5"
						class="size-4"
						aria-hidden="true"
					>
						<path
							stroke-linecap="round"
							stroke-linejoin="round"
							d="M3.3 15.4c-.8.3-1.7-.3-1.7-1.2v-2.1c0-.8.3-1.5 1-1.9 5.5-3.5 13.3-3.5 18.8 0 .7.4 1 1.1 1 1.9v2.1c0 .9-.9 1.5-1.7 1.2l-4-1.4a1.3 1.3 0 0 1-.9-1.2v-1.3a15 15 0 0 0-7.6 0v1.3c0 .5-.4 1-.9 1.2Z"
						/>
					</svg>
				</button>

				<MinimizeButton {minimized} className={controlClass} on:click={() => dispatch('toggle')} />
			</div>
		</div>
	</div>
{/if}
