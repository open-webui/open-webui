<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import MessageComposerShell from '$lib/components/common/MessageComposerShell.svelte';
	import { toast } from 'svelte-sonner';
	import { v4 as uuidv4 } from 'uuid';

	import { tick, getContext, onMount } from 'svelte';
	import { get } from 'svelte/store';

	const i18n: any = getContext('i18n');

	import {
		baseModels,
		channelRequestQueues,
		channels,
		models,
		config,
		mobile,
		settings,
		selectedMachineId,
		machineSkills,
		socket,
		user
	} from '$lib/stores';
	import { processingQueueChannels, processNextInQueue } from '$lib/utils/channelQueue';
	import {
		getMentionUserQueries,
		resolveMentions,
		getChannelMentionCandidates
	} from '$lib/utils/channelMentions';
	import type { Editor } from '@tiptap/core';
	import QueuedMessageItem from '../chat/MessageInput/QueuedMessageItem.svelte';
	import {
		convertHeicToJpeg,
		isHeicImage,
		normalizeImageFile,
		compressImage,
		extractInputVariables,
		getAge,
		getCurrentDateTime,
		getFormattedDate,
		getFormattedTime,
		getUserPosition,
		getUserTimezone,
		getWeekday,
		extractCurlyBraceWords
	} from '$lib/utils';

	import { getSessionUser } from '$lib/apis/auths';

	import { uploadFile } from '$lib/apis/files';
	import { WEBUI_API_BASE_URL, PASTED_TEXT_CHARACTER_LIMIT } from '$lib/constants';

	import { getSuggestionRenderer } from '../common/RichTextInput/suggestions';
	import CommandSuggestionList from '../chat/MessageInput/CommandSuggestionList.svelte';

	import InputMenu from './MessageInput/InputMenu.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import RichTextInput from '../common/RichTextInput.svelte';
	import VoiceRecording from '../chat/MessageInput/VoiceRecording.svelte';
	import FileItem from '../common/FileItem.svelte';
	import Image from '../common/Image.svelte';
	import FilesOverlay from '../chat/MessageInput/FilesOverlay.svelte';
	import InputVariablesModal from '../chat/MessageInput/InputVariablesModal.svelte';
	import MentionList from './MessageInput/MentionList.svelte';
	import Skeleton from '../chat/Messages/Skeleton.svelte';
	import XMark from '../icons/XMark.svelte';
	import Mic from '../icons/Mic.svelte';
	import PlusAlt from '../icons/PlusAlt.svelte';

	export let placeholder: string | undefined = undefined;
	export let chatInputElement: any;

	export let id: string | null = null;
	let inputRoot: HTMLDivElement;
	$: inputId = `channel-input-${channel?.id ?? ''}-${parentId ?? 'main'}`;
	export let channel: any = null;
	export let messages: any[] | null = [];

	export let typingUsers = [];
	export let inputLoading = false;

	export let onSubmit: Function = (e) => {};
	export let onChange: Function = (e) => {};
	export let onStop: Function = (e) => {};

	export let scrollEnd = true;
	export let scrollToBottom: Function = () => {};

	export let disabled = false;
	export let acceptFiles = true;
	export let showFormattingToolbar = true;

	export let userSuggestions = false;
	export let channelSuggestions = false;

	export let replyToMessage: any = null;

	export let typingUsersClassName = 'from-base-0 dark:from-base-900';

	let loaded = false;
	let draggedOver = false;
	let shiftKey = false;

	let recording = false;
	let content = '';
	let inputEditor: Editor | null = null;
	let files: any[] = [];
	let isDestroyed = false;
	$: parentId = id === 'root' ? null : id;
	$: queueKey = JSON.stringify([$user?.id, channel?.id, parentId]);
	$: messageQueue = $channelRequestQueues[queueKey] ?? [];

	let filesInputElement;
	let inputFiles;

	let showInputVariablesModal = false;
	let inputVariablesModalCallback: (variableValues: Record<string, any>) => void;
	let inputVariables: Record<string, any> = {};
	let inputVariableValues = {};

	const inputVariableHandler = async (text: string): Promise<string> => {
		inputVariables = extractInputVariables(text);

		// No variables? return the original text immediately.
		if (Object.keys(inputVariables).length === 0) {
			return text;
		}

		// Show modal and wait for the user's input.
		showInputVariablesModal = true;
		return await new Promise<string>((resolve) => {
			inputVariablesModalCallback = (variableValues) => {
				inputVariableValues = { ...inputVariableValues, ...variableValues };
				replaceVariables(inputVariableValues);
				showInputVariablesModal = false;
				resolve(text);
			};
		});
	};

	const textVariableHandler = async (text: string) => {
		if (text.includes('{{CLIPBOARD}}')) {
			let clipboardText: string;
			try {
				clipboardText = await navigator.clipboard.readText();
			} catch (error) {
				toast.error($i18n.t('Failed to read clipboard contents'));
				clipboardText = '{{CLIPBOARD}}';
			}

			let clipboardItems: ClipboardItem[] = [];
			try {
				clipboardItems = await navigator.clipboard.read();
			} catch (error) {
				console.error('Failed to read clipboard items:', error);
			}

			for (const item of clipboardItems) {
				// Check for known image types
				for (const type of item.types) {
					if (type.startsWith('image/')) {
						const blob = await item.getType(type);
						const file = new File([blob], `clipboard-image.${type.split('/')[1]}`, {
							type: type
						});

						inputFilesHandler([file]);
					}
				}
			}

			text = text.replaceAll('{{CLIPBOARD}}', () => clipboardText.replaceAll('\r\n', '\n'));
		}

		if (text.includes('{{USER_LOCATION}}')) {
			let location;
			try {
				location = await getUserPosition();
			} catch (error) {
				toast.error($i18n.t('Location access not allowed'));
				location = 'LOCATION_UNKNOWN';
			}
			text = text.replaceAll('{{USER_LOCATION}}', String(location));
		}

		const sessionUser = await getSessionUser(getAccessToken());

		if (text.includes('{{USER_NAME}}')) {
			const name = sessionUser?.name || 'User';
			text = text.replaceAll('{{USER_NAME}}', name);
		}

		if (text.includes('{{USER_EMAIL}}')) {
			const email = sessionUser?.email || '';

			if (email) {
				text = text.replaceAll('{{USER_EMAIL}}', email);
			}
		}

		if (text.includes('{{USER_ROLE}}')) {
			const role = sessionUser?.role || '';

			if (role) {
				text = text.replaceAll('{{USER_ROLE}}', role);
			}
		}

		if (text.includes('{{USER_BIO}}')) {
			const bio = sessionUser?.bio || '';

			if (bio) {
				text = text.replaceAll('{{USER_BIO}}', bio);
			}
		}

		if (text.includes('{{USER_GENDER}}')) {
			const gender = sessionUser?.gender || '';

			if (gender) {
				text = text.replaceAll('{{USER_GENDER}}', gender);
			}
		}

		if (text.includes('{{USER_BIRTH_DATE}}')) {
			const birthDate = sessionUser?.date_of_birth || '';

			if (birthDate) {
				text = text.replaceAll('{{USER_BIRTH_DATE}}', birthDate);
			}
		}

		if (text.includes('{{USER_AGE}}')) {
			const birthDate = sessionUser?.date_of_birth || '';

			if (birthDate) {
				// calculate age using date
				const age = getAge(birthDate);
				text = text.replaceAll('{{USER_AGE}}', age);
			}
		}

		if (text.includes('{{USER_LANGUAGE}}')) {
			const language = localStorage.getItem('locale') || 'en-US';
			text = text.replaceAll('{{USER_LANGUAGE}}', language);
		}

		if (text.includes('{{CURRENT_DATE}}')) {
			const date = getFormattedDate();
			text = text.replaceAll('{{CURRENT_DATE}}', date);
		}

		if (text.includes('{{CURRENT_TIME}}')) {
			const time = getFormattedTime();
			text = text.replaceAll('{{CURRENT_TIME}}', time);
		}

		if (text.includes('{{CURRENT_DATETIME}}')) {
			const dateTime = getCurrentDateTime();
			text = text.replaceAll('{{CURRENT_DATETIME}}', dateTime);
		}

		if (text.includes('{{CURRENT_TIMEZONE}}')) {
			const timezone = getUserTimezone();
			text = text.replaceAll('{{CURRENT_TIMEZONE}}', timezone);
		}

		if (text.includes('{{CURRENT_WEEKDAY}}')) {
			const weekday = getWeekday();
			text = text.replaceAll('{{CURRENT_WEEKDAY}}', weekday);
		}

		return text;
	};

	const replaceVariables = (variables: Record<string, any>) => {
		console.log('Replacing variables:', variables);

		const chatInput = inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`);

		if (chatInput) {
			chatInputElement.replaceVariables(variables);
			if (!$mobile) chatInputElement.focus();
		}
	};

	export const setText = async (text?: string, cb?: (text: string) => void) => {
		const chatInput = inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`);

		if (chatInput) {
			if (text !== '') {
				text = await textVariableHandler(text || '');
			}

			chatInputElement?.setText(text);
			if (!$mobile) chatInputElement?.focus();

			if (text !== '') {
				text = await inputVariableHandler(text);
			}

			await tick();
			if (cb) await cb(text);
		}
	};

	const getCommand = () => {
		const chatInput = inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`);
		let word = '';

		if (chatInput) {
			word = chatInputElement?.getWordAtDocPos();
		}

		return word;
	};

	const replaceCommandWithText = (text) => {
		const chatInput = inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`);
		if (!chatInput) return;

		chatInputElement?.replaceCommandWithText(text);
	};

	const insertTextAtCursor = async (text: string) => {
		const chatInput = inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`);
		if (!chatInput) return;

		text = await textVariableHandler(text);

		if (command) {
			replaceCommandWithText(text);
		} else {
			chatInputElement?.insertContent(text);
		}

		await tick();
		text = await inputVariableHandler(text);
		await tick();

		const chatInputContainer = inputRoot?.querySelector<HTMLElement>('[id="chat-input-container"]');
		if (chatInputContainer) {
			chatInputContainer.scrollTop = chatInputContainer.scrollHeight;
		}

		await tick();
		if (chatInput) {
			if (!$mobile) chatInput.focus();
			chatInput.dispatchEvent(new Event('input'));

			const words = extractCurlyBraceWords(prompt);

			if (words.length > 0) {
				const word = words.at(0);
				await tick();
			} else {
				chatInput.scrollTop = chatInput.scrollHeight;
			}
		}
	};

	let command = '';

	export let showCommands = false;
	$: showCommands = ['/'].includes(command?.charAt(0));
	let suggestions = null;

	const screenCaptureHandler = async () => {
		try {
			// Request screen media
			const mediaStream = await navigator.mediaDevices.getDisplayMedia({
				video: { cursor: 'never' },
				audio: false
			});
			// Once the user selects a screen, temporarily create a video element
			const video = document.createElement('video');
			video.srcObject = mediaStream;
			// Ensure the video loads without affecting user experience or tab switching
			await video.play();
			// Set up the canvas to match the video dimensions
			const canvas = document.createElement('canvas');
			canvas.width = video.videoWidth;
			canvas.height = video.videoHeight;
			// Grab a single frame from the video stream using the canvas
			const context = canvas.getContext('2d');
			context.drawImage(video, 0, 0, canvas.width, canvas.height);
			// Stop all video tracks (stop screen sharing) after capturing the image
			mediaStream.getTracks().forEach((track) => track.stop());

			// bring back focus to this current tab, so that the user can see the screen capture
			window.focus();

			// Convert the canvas to a Base64 image URL
			const imageUrl = canvas.toDataURL('image/png');
			const blob = await (await fetch(imageUrl)).blob();
			const file = new File([blob], `screen-capture-${Date.now()}.png`, { type: 'image/png' });
			inputFilesHandler([file]);
			// Clean memory: Clear video srcObject
			video.srcObject = null;
		} catch (error) {
			// Handle any errors (e.g., user cancels screen sharing)
			console.error('Error capturing screen:', error);
		}
	};

	const inputFilesHandler = async (inputFiles) => {
		inputFiles.forEach(async (file) => {
			console.info('Processing file:', {
				name: file.name,
				type: file.type,
				size: file.size,
				extension: file.name.split('.').at(-1)
			});

			if (
				($config?.file?.max_size ?? null) !== null &&
				file.size > ($config?.file?.max_size ?? 0) * 1024 * 1024
			) {
				console.error('File exceeds max size limit:', {
					fileSize: file.size,
					maxSize: ($config?.file?.max_size ?? 0) * 1024 * 1024
				});
				toast.error(
					$i18n.t(`File size should not exceed {{maxSize}} MB.`, {
						maxSize: $config?.file?.max_size
					})
				);
				return;
			}

			file = await normalizeImageFile(file);
			const image = file.type.startsWith('image/') || isHeicImage(file);
			uploadFileHandler(file, !image, image);
		});
	};

	const prepareImageFileHandler = async (file: File) => {
		const compressImageHandler = async (imageUrl: string, settings: any = {}, config: any = {}) => {
			// Quick shortcut so we don’t do unnecessary work.
			const settingsCompression =
				(settings?.imageCompression ?? false) && (settings?.imageCompressionInChannels ?? true);
			const configWidth = config?.file?.image_compression?.width ?? null;
			const configHeight = config?.file?.image_compression?.height ?? null;

			// If neither settings nor config wants compression, return original URL.
			if (!settingsCompression && !configWidth && !configHeight) {
				return imageUrl;
			}

			// Default to null (no compression unless set)
			let width = null;
			let height = null;

			// If user/settings want compression, pick their preferred size.
			if (settingsCompression) {
				width = settings?.imageCompressionSize?.width || null;
				height = settings?.imageCompressionSize?.height || null;
			}

			// Apply config limits as an upper bound if any
			if (configWidth && (width === null || width > configWidth)) {
				width = configWidth;
			}
			if (configHeight && (height === null || height > configHeight)) {
				height = configHeight;
			}

			// Do the compression if required
			if (width || height) {
				return await compressImage(imageUrl, width, height);
			}
			return imageUrl;
		};
		const imageFile = isHeicImage(file) ? await convertHeicToJpeg(file).catch(() => null) : file;
		if (!imageFile) throw new Error($i18n.t('Failed to read file'));
		const imageUrl = await new Promise<string>((resolve, reject) => {
			const reader = new FileReader();
			reader.onload = () => resolve(reader.result as string);
			reader.onerror = () => reject(reader.error);
			reader.readAsDataURL(imageFile);
		});
		const compressed = await compressImageHandler(imageUrl, $settings, $config);
		const blob = await (await fetch(compressed as string)).blob();
		return new File([blob], imageFile.name, { type: imageFile.type });
	};

	const uploadFileHandler = async (file: File, process = true, prepareImage = false) => {
		const targetChannelId = channel.id;
		const targetQueueKey = queueKey;
		const senderId = $user?.id;
		const tempItemId = uuidv4();
		const fileItem: any = {
			type: 'file',
			file: '',
			id: null,
			url: '',
			name: file.name,
			collection_name: '',
			status: 'uploading',
			size: file.size,
			error: '',
			itemId: tempItemId
		};

		if (fileItem.size == 0) {
			toast.error($i18n.t('You cannot upload an empty file.'));
			return null;
		}

		files = [...files, fileItem];

		try {
			if (prepareImage) file = await prepareImageFileHandler(file);
			if (get(user)?.id !== senderId) return;
			// During the file upload, file content is automatically extracted.
			// If the file is an audio file, provide the language for STT.
			let metadata = {
				channel_id: targetChannelId,
				// If the file is an audio file, provide the language for STT.
				...((file.type.startsWith('audio/') || file.type.startsWith('video/')) &&
				$settings?.audio?.stt?.language
					? {
							language: $settings?.audio?.stt?.language
						}
					: {})
			};

			const uploadedFile = await uploadFile(getAccessToken(), file, metadata, process);

			if (uploadedFile) {
				console.info('File upload completed:', {
					id: uploadedFile.id,
					name: fileItem.name,
					collection: uploadedFile?.meta?.collection_name
				});

				if (uploadedFile.error) {
					console.error('File upload warning:', uploadedFile.error);
					toast.warning(uploadedFile.error);
				}

				fileItem.status = uploadedFile.error ? 'error' : 'uploaded';
				fileItem.error = uploadedFile.error ?? '';
				fileItem.file = uploadedFile;
				fileItem.id = uploadedFile.id;
				fileItem.collection_name =
					uploadedFile?.meta?.collection_name || uploadedFile?.collection_name;
				fileItem.content_type = uploadedFile.meta?.content_type || uploadedFile.content_type;
				fileItem.url = `${uploadedFile.id}`;

				files = files;
			} else {
				throw new Error($i18n.t('Failed to upload file.'));
			}
		} catch (e) {
			fileItem.status = 'error';
			fileItem.error = String(e);
			toast.error(`${e}`);
			files = files.filter((item) => item?.itemId !== tempItemId);
		} finally {
			channelRequestQueues.update((q) => {
				for (const item of q[targetQueueKey] ?? []) {
					item.files = item.files.map((file) =>
						file.itemId === fileItem.itemId ? fileItem : file
					);
				}
				return q;
			});
			void processNextInQueue(targetQueueKey);
		}
	};

	const handleKeyDown = (event: KeyboardEvent) => {
		if (!inputRoot?.contains(event.target as Node)) return;
		if (event.key === 'Shift') {
			shiftKey = true;
		}

		if (event.key === 'Escape') {
			draggedOver = false;
		}
	};

	const handleKeyUp = (event: KeyboardEvent) => {
		if (event.key === 'Shift') {
			shiftKey = false;
		}
	};

	const handleBlur = () => {
		shiftKey = false;
	};

	const onDragOver = (e: DragEvent) => {
		e.preventDefault();

		// Check if a file is being draggedOver.
		if (e.dataTransfer?.types?.includes('Files')) {
			draggedOver = true;
		} else {
			draggedOver = false;
		}
	};

	const onDragLeave = () => {
		draggedOver = false;
	};

	const onDrop = async (e: DragEvent) => {
		e.preventDefault();

		if (e.dataTransfer?.files && acceptFiles) {
			const inputFiles = Array.from(e.dataTransfer?.files);
			if (inputFiles && inputFiles.length > 0) {
				console.log(inputFiles);
				inputFilesHandler(inputFiles);
			}
		}

		draggedOver = false;
	};

	const editQueuedMessage = (messageId: string) => {
		if (content || files.length || replyToMessage) return;
		const entry = messageQueue.find((item) => item.id === messageId);
		if (!entry || entry.sending) return;
		deleteQueuedMessage(messageId);
		content = entry.prompt;
		files = entry.files;
		replyToMessage = entry.reply_to_message;
		chatInputElement?.setText(content);
		if (!$mobile) chatInputElement?.focus();
	};

	const deleteQueuedMessage = (messageId: string) => {
		channelRequestQueues.update((q) => ({
			...q,
			[queueKey]: (q[queueKey] ?? []).filter((item) => item.id !== messageId || item.sending)
		}));
		void processNextInQueue(queueKey);
	};

	const resolveInputMentions = async () => {
		const targetQueueKey = queueKey;
		const editor = inputEditor;
		if (editor && /[@#]/.test(content)) {
			const state = editor.state;
			try {
				const candidates = await getChannelMentionCandidates(
					getAccessToken(),
					channel.id,
					getMentionUserQueries(state.doc),
					{
						users: userSuggestions,
						apps: $config?.features?.enable_apps ?? false,
						models: $baseModels,
						channels: channelSuggestions ? $channels : []
					}
				);
				if (isDestroyed || targetQueueKey !== queueKey || editor.isDestroyed) return false;
				const tr = resolveMentions(state, candidates);
				// A paste lookup may have finished while Send was waiting for the same result.
				if (editor.state.doc.eq(tr.doc)) return true;
				if (editor.state.doc !== state.doc) return false;
				if (tr.docChanged) editor.view.dispatch(tr);
			} catch (error) {
				toast.error(`${error}`);
				return false;
			}
		}
		return true;
	};

	const submitHandler = async () => {
		if (disabled || !$user?.id || (content === '' && files.length === 0)) return;

		const targetQueueKey = queueKey;
		if (inputEditor && /[@#]/.test(content) && !(await resolveInputMentions())) return;
		if (content === '' && files.length === 0) return;
		const entry = {
			id: uuidv4(),
			prompt: content,
			files,
			user_id: $user.id,
			channel_id: channel.id,
			parent_id: parentId,
			reply_to_message: replyToMessage
		};
		const queued =
			processingQueueChannels.has(targetQueueKey) ||
			messageQueue.length > 0 ||
			files.some((file) => ['uploading', 'error'].includes(file.status));
		content = '';
		files = [];
		replyToMessage = null;
		chatInputElement?.setText('');
		if (
			$mobile &&
			document.activeElement instanceof HTMLElement &&
			inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`)?.contains(document.activeElement)
		) {
			document.activeElement.blur();
		}

		if (queued) {
			channelRequestQueues.update((q) => ({
				...q,
				[targetQueueKey]: [...(q[targetQueueKey] ?? []), entry]
			}));
			void processNextInQueue(targetQueueKey);
		} else {
			processingQueueChannels.add(targetQueueKey);
			try {
				const res = await onSubmit({
					content: entry.prompt,
					data: { files: entry.files },
					channel_id: entry.channel_id,
					parent_id: entry.parent_id,
					reply_to_message: entry.reply_to_message
				});
				if (!res) {
					channelRequestQueues.update((q) => ({
						...q,
						[targetQueueKey]: [
							{ ...entry, error: 'Failed to send message' },
							...(q[targetQueueKey] ?? [])
						]
					}));
				}
			} finally {
				processingQueueChannels.delete(targetQueueKey);
				void processNextInQueue(targetQueueKey);
			}
		}

		await tick();
		if (!$mobile && !isDestroyed && targetQueueKey === queueKey)
			chatInputElement?.focus({ preventScroll: true });
	};

	$: if (content) {
		onChange();
	}

	onMount(() => {
		const unsubscribe = channelRequestQueues.subscribe(() => {
			files = [...files];
		});
		suggestions = [
			{
				char: '@',
				render: getSuggestionRenderer(MentionList, {
					i18n,
					triggerChar: '@',
					modelSuggestions: true,
					userSuggestions,
					channelId: channel?.id
				})
			},
			...(channelSuggestions
				? [
						{
							char: '#',
							render: getSuggestionRenderer(MentionList, {
								i18n,
								triggerChar: '#',
								channelSuggestions
							})
						}
					]
				: []),
			{
				char: '/',
				command: ({ editor, range, props }) => {
					if (props?.type === 'prompt') {
						void insertTextAtCursor(props.content ?? '');
						return;
					}

					editor
						.chain()
						.focus()
						.insertContentAt(range, [
							{
								type: 'mention',
								attrs: { ...props, mentionSuggestionChar: '/' }
							},
							{ type: 'text', text: ' ' }
						])
						.run();
				},
				render: getSuggestionRenderer(CommandSuggestionList, {
					selectedMachineId,
					machineSkills,
					i18n,
					onSelect: (e) => {
						const { type, data } = e;

						if (type === 'model') {
							console.log('Selected model:', data);
						}

						inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`)?.focus();
					},

					insertTextHandler: insertTextAtCursor,
					onUpload: (e) => {
						const { type, data } = e;

						if (type === 'file') {
							if (files.find((f) => f.id === data.id)) {
								return;
							}
							files = [
								...files,
								{
									...data,
									status: 'processed'
								}
							];
						}
					}
				})
			},
			{
				char: ':',
				allowSpaces: false,
				command: ({ editor, range, props }) => {
					// Convert the Unicode hex codepoint (e.g. "1F44B") to the actual emoji character (👋)
					const codepoint = props.id;
					const emoji = codepoint
						.split('-')
						.map((cp) => String.fromCodePoint(parseInt(cp, 16)))
						.join('');
					editor.chain().focus().deleteRange(range).insertContent(emoji).run();
				},
				render: getSuggestionRenderer(CommandSuggestionList, {
					selectedMachineId,
					machineSkills,
					i18n,
					onSelect: (e) => {
						inputRoot?.querySelector<HTMLElement>(`[id="${inputId}"]`)?.focus();
					},

					insertTextHandler: insertTextAtCursor,
					onUpload: () => {}
				})
			}
		];
		loaded = true;

		window.setTimeout(() => {
			if (chatInputElement && !$mobile) {
				chatInputElement.focus();
			}
		}, 100);

		window.addEventListener('keydown', handleKeyDown);
		window.addEventListener('keyup', handleKeyUp);
		window.addEventListener('blur', handleBlur);

		let dropzoneElement: HTMLElement | null = null;
		const initialize = async () => {
			await tick();
			if (isDestroyed) return;

			dropzoneElement = inputRoot?.closest<HTMLElement>('[id="channel-container"]') ?? null;
			if (dropzoneElement) {
				dropzoneElement.addEventListener('dragover', onDragOver);
				dropzoneElement.addEventListener('drop', onDrop);
				dropzoneElement.addEventListener('dragleave', onDragLeave);
			}
		};
		initialize();

		return () => {
			unsubscribe();
			isDestroyed = true;

			window.removeEventListener('keydown', handleKeyDown);
			window.removeEventListener('keyup', handleKeyUp);
			window.removeEventListener('blur', handleBlur);

			if (dropzoneElement) {
				dropzoneElement.removeEventListener('dragover', onDragOver);
				dropzoneElement.removeEventListener('drop', onDrop);
				dropzoneElement.removeEventListener('dragleave', onDragLeave);
			}
		};
	});
</script>

{#if loaded}
	<FilesOverlay show={draggedOver} />

	{#if acceptFiles}
		<input
			bind:this={filesInputElement}
			bind:files={inputFiles}
			type="file"
			hidden
			multiple
			on:change={async () => {
				if (inputFiles && inputFiles.length > 0) {
					inputFilesHandler(Array.from(inputFiles));
				} else {
					toast.error($i18n.t(`File not found.`));
				}

				filesInputElement.value = '';
			}}
		/>
	{/if}

	<InputVariablesModal
		bind:show={showInputVariablesModal}
		variables={inputVariables}
		onSave={inputVariablesModalCallback}
	/>

	<div bind:this={inputRoot} data-composer-id={inputId} class="bg-transparent">
		<div class="max-w-full mx-auto inset-x-0 relative">
			<div
				class="absolute top-0 start-0 end-0 mx-auto inset-x-0 bg-transparent flex justify-center"
			>
				<div class="flex flex-col px-3 w-full">
					<div class="relative">
						{#if scrollEnd === false}
							<div
								class=" absolute -top-12 start-0 end-0 flex justify-center z-30 pointer-events-none"
							>
								<button
									aria-label={$i18n.t('Scroll to bottom')}
									class=" bg-base-0 border border-base-100 dark:border-none dark:bg-base-0/20 p-1.5 rounded-full pointer-events-auto"
									on:click={() => {
										scrollEnd = true;
										scrollToBottom();
									}}
								>
									<svg
										xmlns="http://www.w3.org/2000/svg"
										viewBox="0 0 20 20"
										fill="currentColor"
										class="w-5 h-5"
									>
										<path
											fill-rule="evenodd"
											d="M10 3a.75.75 0 01.75.75v10.638l3.96-4.158a.75.75 0 111.08 1.04l-5.25 5.5a.75.75 0 01-1.08 0l-5.25-5.5a.75.75 0 111.08-1.04l3.96 4.158V3.75A.75.75 0 0110 3z"
											clip-rule="evenodd"
										/>
									</svg>
								</button>
							</div>
						{/if}
					</div>

					{#if typingUsers.length > 0}
						<div
							class=" -mt-7 pb-2.5 bg-gradient-to-t to-transparent {typingUsersClassName} pointer-events-none select-none"
						>
							<div class=" text-xs px-1 mt-1.5 flex items-center gap-1.5">
								<Skeleton size="xs" />

								<div>
									<span class=" font-normal text-base-1000 dark:text-base-0">
										{typingUsers.map((user) => user.name).join(', ')}
									</span>
									{$i18n.t('is typing...')}
								</div>
							</div>
						</div>
					{/if}
				</div>
			</div>

			<div
				class="{disabled ? 'opacity-50 pointer-events-none cursor-not-allowed' : ''} relative z-20"
			>
				{#if recording}
					<VoiceRecording
						bind:recording
						onCancel={async () => {
							recording = false;

							await tick();

							if (!$mobile && chatInputElement) {
								chatInputElement.focus();
							}
						}}
						onConfirm={async (data) => {
							const { text, filename } = data;
							recording = false;

							await tick();
							insertTextAtCursor(text);

							await tick();

							if (!$mobile && chatInputElement) {
								chatInputElement.focus();
							}
						}}
					/>
				{:else}
					<form
						class="w-full flex flex-col gap-1.5"
						on:submit|preventDefault={() => {
							submitHandler();
						}}
					>
						{#if messageQueue.length > 0}
							<div
								class="mb-1 mx-2 py-0.5 px-1.5 rounded-2xl bg-base-0 dark:bg-base-900/60 border border-base-100 dark:border-base-800/50 overflow-x-hidden overflow-y-auto max-h-[25vh]"
							>
								{#each messageQueue as entry (entry.id)}
									<QueuedMessageItem
										id={entry.id}
										content={entry.prompt}
										files={entry.files}
										sending={entry.sending ?? false}
										error={entry.error ?? ''}
										onSendNow={(messageId) => processNextInQueue(queueKey, messageId)}
										onEdit={content || files.length || replyToMessage
											? undefined
											: editQueuedMessage}
										onDelete={deleteQueuedMessage}
									/>
								{/each}
							</div>
						{/if}
						<MessageComposerShell id="message-input-container">
							{#if replyToMessage !== null}
								<div class="px-3 pt-2 text-start w-full flex flex-col z-10">
									<div class="flex items-center justify-between w-full">
										<div
											class="min-w-0 flex items-center gap-2 text-xs text-base-500 dark:text-base-400"
										>
											<div class="translate-y-[0.5px]">
												<span class=""
													>{$i18n.t('Replying to {{NAME}}', {
														NAME: replyToMessage?.meta?.model_name ?? replyToMessage.user.name
													})}</span
												>
											</div>
										</div>
										<div>
											<button
												class="flex h-6 shrink-0 items-center justify-center rounded-md text-base-500 dark:text-base-400 hover:text-base-900 dark:hover:text-base-100 px-0"
												aria-label={$i18n.t('Cancel')}
												type="button"
												on:click={() => {
													replyToMessage = null;
												}}
											>
												<XMark className="size-3.5" />
											</button>
										</div>
									</div>
								</div>
							{/if}

							{#if files.length > 0}
								<div class="mx-2 mt-2.5 -mb-1 flex flex-wrap gap-2">
									{#each files as file, fileIdx}
										{#if file.type === 'image' || (file?.content_type ?? '').startsWith('image/')}
											{@const fileUrl =
												file.url.startsWith('data') || file.url.startsWith('http')
													? file.url
													: `${WEBUI_API_BASE_URL}/files/${file.url}${file?.content_type ? '/content' : ''}`}
											<div class=" relative group">
												<div class="relative">
													<Image
														src={fileUrl}
														alt=""
														imageClassName=" size-10 rounded-xl object-cover"
													/>
												</div>
												<div class=" absolute -top-1 -end-1">
													<button
														class=" bg-base-0 text-base-1000 border border-base-0 rounded-full hover-reveal transition"
														type="button"
														aria-label={$i18n.t('Remove file')}
														on:click={() => {
															files.splice(fileIdx, 1);
															files = files;
															if (!$mobile) chatInputElement?.focus();
														}}
													>
														<svg
															xmlns="http://www.w3.org/2000/svg"
															viewBox="0 0 20 20"
															fill="currentColor"
															class="w-4 h-4"
														>
															<path
																d="M6.28 5.22a.75.75 0 00-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 101.06 1.06L10 11.06l3.72 3.72a.75.75 0 101.06-1.06L11.06 10l3.72-3.72a.75.75 0 00-1.06-1.06L10 8.94 6.28 5.22z"
															/>
														</svg>
													</button>
												</div>
											</div>
										{:else}
											<FileItem
												item={file}
												name={file.name}
												type={file.type}
												size={file?.size}
												small={true}
												loading={file.status === 'uploading'}
												dismissible={true}
												edit={true}
												on:dismiss={() => {
													files.splice(fileIdx, 1);
													files = files;
													if (!$mobile) chatInputElement?.focus();
												}}
												on:click={() => {
													console.log(file);
												}}
											/>
										{/if}
									{/each}
								</div>
							{/if}

							<div class="px-2">
								<div
									class="scrollbar-hidden rtl:text-right ltr:text-left bg-transparent dark:text-base-100 outline-hidden w-full pt-2 pb-0.5 px-1 resize-none h-fit max-h-96 overflow-auto"
								>
									{#key $settings?.richTextInput && $settings?.showFormattingToolbar}
										<RichTextInput
											id={inputId}
											className="input-prose min-h-fit h-full text-sm!"
											bind:this={chatInputElement}
											bind:editor={inputEditor}
											json={true}
											messageInput={true}
											editable={!disabled}
											placeholder={placeholder ?? $i18n.t('Type here...')}
											richText={$settings?.richTextInput ?? true}
											showFormattingToolbar={$settings?.showFormattingToolbar ?? false}
											shiftEnter={!($settings?.ctrlEnterToSend ?? false) &&
												!$mobile &&
												!(
													'ontouchstart' in window ||
													navigator.maxTouchPoints > 0 ||
													navigator.msMaxTouchPoints > 0
												)}
											largeTextAsFile={($settings?.largeTextAsFile ?? false) && !shiftKey}
											floatingMenuPlacement={'top-start'}
											{suggestions}
											on:pasted={resolveInputMentions}
											onChange={(e) => {
												const { md } = e;
												content = md;
												command = getCommand();
											}}
											on:keydown={async (e) => {
												e = e.detail.event;
												// IME confirmation must finish before a shortcut can send and clear the editor.
												if (e.isComposing || e.keyCode === 229 || inputEditor?.view.composing)
													return;

												const isCtrlPressed = e.ctrlKey || e.metaKey; // metaKey is for Cmd key on Mac

												const suggestionsContainerElement =
													document.getElementById('suggestions-container');

												if (!suggestionsContainerElement) {
													if (
														e.key === 'ArrowUp' &&
														!e.isComposing &&
														!isCtrlPressed &&
														!e.shiftKey &&
														!e.altKey &&
														!disabled &&
														content === '' &&
														files.length === 0
													) {
														const message = messages?.find(
															(message) => message.user_id === $user?.id && !message.temp_id
														);
														if (message) {
															const messageId = parentId ? `${parentId}-${message.id}` : message.id;
															const editButton = document.getElementById(
																`edit-message-${messageId}`
															);
															if (editButton) {
																e.preventDefault();
																editButton.click();
															}
														}
													}
													if (
														!$mobile ||
														!(
															'ontouchstart' in window ||
															navigator.maxTouchPoints > 0 ||
															navigator.msMaxTouchPoints > 0
														)
													) {
														// Uses keyCode '13' for Enter key for chinese/japanese keyboards
														const enterPressed =
															($settings?.ctrlEnterToSend ?? false)
																? (e.key === 'Enter' || e.keyCode === 13) && isCtrlPressed
																: (e.key === 'Enter' || e.keyCode === 13) && !e.shiftKey;

														if (enterPressed) {
															e.preventDefault();
															if (content !== '' || files.length > 0) {
																submitHandler();
															}
														}
													}
												}

												if (e.key === 'Escape') {
													console.info('Escape');
													replyToMessage = null;
												}
											}}
											on:paste={async (e) => {
												e = e.detail.event;
												console.log(e);

												const clipboardData = e.clipboardData || window.clipboardData;

												if (clipboardData && clipboardData.items) {
													for (const item of clipboardData.items) {
														if (item.type === 'text/plain') {
															if (($settings?.largeTextAsFile ?? false) && !shiftKey) {
																const text = clipboardData.getData('text/plain');

																if (text.length > PASTED_TEXT_CHARACTER_LIMIT) {
																	e.preventDefault();
																	const blob = new Blob([text], { type: 'text/plain' });
																	const file = new File([blob], `Pasted_Text_${Date.now()}.txt`, {
																		type: 'text/plain'
																	});

																	await uploadFileHandler(file);
																}
															}
														} else {
															const file = item.getAsFile();
															if (file) {
																await inputFilesHandler([file]);
																e.preventDefault();
															}
														}
													}
												}
											}}
										/>
									{/key}
								</div>
							</div>

							<div class="flex items-center justify-between gap-2 mt-0.5 mb-2 mx-0.5 max-w-full">
								<div class="ms-1 flex items-center flex-1 min-w-0">
									<slot name="menu">
										{#if acceptFiles}
											<InputMenu
												{screenCaptureHandler}
												uploadFilesHandler={() => {
													filesInputElement.click();
												}}
											>
												<button
													id="input-menu-button"
													class="bg-transparent hover:bg-base-100/40 text-base-700 dark:text-base-0 dark:hover:bg-base-800/40 rounded-full size-[1.875rem] flex justify-center items-center outline-hidden focus:outline-hidden shrink-0"
													type="button"
													aria-label={$i18n.t('More')}
												>
													<PlusAlt className="size-5" />
												</button>
											</InputMenu>
										{/if}
									</slot>
								</div>

								<div class="me-1 flex items-center gap-1 shrink-0">
									{#if content === ''}
										<Tooltip content={$i18n.t('Record voice')}>
											<button
												id="voice-input-button"
												class=" text-base-600 dark:text-base-300 hover:text-base-700 dark:hover:text-base-200 transition rounded-full p-1.5 self-center me-0.5"
												type="button"
												on:click={async () => {
													try {
														let stream = await navigator.mediaDevices
															.getUserMedia({ audio: true })
															.catch(function (err) {
																toast.error(
																	$i18n.t(
																		`Permission denied when accessing microphone: {{error}}`,
																		{
																			error: err
																		}
																	)
																);
																return null;
															});

														if (stream) {
															recording = true;
															const tracks = stream.getTracks();
															tracks.forEach((track) => track.stop());
														}
														stream = null;
													} catch {
														toast.error($i18n.t('Permission denied when accessing microphone'));
													}
												}}
												aria-label={$i18n.t('Voice Input')}
											>
												<Mic className="size-[1.125rem]" />
											</button>
										</Tooltip>
									{/if}

									<div class=" flex items-center">
										{#if inputLoading && onStop}
											<div class=" flex items-center">
												<Tooltip content={$i18n.t('Stop')}>
													<button
														aria-label={$i18n.t('Stop')}
														class="bg-base-0 hover:bg-base-100 text-base-800 dark:bg-base-700 dark:text-base-0 dark:hover:bg-base-800 transition rounded-full p-[0.3125rem]"
														on:click={() => {
															onStop();
														}}
													>
														<svg
															xmlns="http://www.w3.org/2000/svg"
															viewBox="0 0 24 24"
															fill="currentColor"
															class="size-5"
														>
															<path
																fill-rule="evenodd"
																d="M2.25 12c0-5.385 4.365-9.75 9.75-9.75s9.75 4.365 9.75 9.75-4.365 9.75-9.75 9.75S2.25 17.385 2.25 12zm6-2.438c0-.724.588-1.312 1.313-1.312h4.874c.725 0 1.313.588 1.313 1.313v4.874c0 .725-.588 1.313-1.313 1.313H9.564a1.312 1.312 0 01-1.313-1.313V9.564z"
																clip-rule="evenodd"
															/>
														</svg>
													</button>
												</Tooltip>
											</div>
										{:else}
											<div class=" flex items-center">
												<Tooltip content={$i18n.t('Send message')}>
													<button
														id="send-message-button"
														aria-label={$i18n.t('Send message')}
														class="{content !== '' || files.length !== 0
															? 'bg-base-1000 text-base-0 hover:bg-base-900 dark:bg-base-0 dark:text-base-1000 dark:hover:bg-base-100 '
															: 'text-base-0 bg-base-200 dark:text-base-900 dark:bg-base-700 disabled'} transition rounded-full p-[0.3125rem] self-center"
														type="submit"
														disabled={content === '' && files.length === 0}
													>
														<svg
															xmlns="http://www.w3.org/2000/svg"
															viewBox="0 0 16 16"
															fill="currentColor"
															class="size-5"
														>
															<path
																fill-rule="evenodd"
																d="M8 14a.75.75 0 0 1-.75-.75V4.56L4.03 7.78a.75.75 0 0 1-1.06-1.06l4.5-4.5a.75.75 0 0 1 1.06 0l4.5 4.5a.75.75 0 0 1-1.06 1.06L8.75 4.56v8.69A.75.75 0 0 1 8 14Z"
																clip-rule="evenodd"
															/>
														</svg>
													</button>
												</Tooltip>
											</div>
										{/if}
									</div>
								</div>
							</div>
						</MessageComposerShell>
					</form>
				{/if}
			</div>
		</div>
	</div>
{/if}
