<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { resolveMachineTarget } from '$lib/apis/machines';
	import type { MachineContext } from '$lib/types';
	import { estimateRequestTokens, getContextBreakdown } from '$lib/utils/contextUsage';
	import { resolveLocalizedFunction } from '$lib/utils/localizedContent';
	import { functions as localizedFunctions } from '$lib/stores';
	import DOMPurify from 'dompurify';
	import { toast } from 'svelte-sonner';

	import { marked } from 'marked';
	import { DOMParser } from 'prosemirror-model';
	import { Selection, TextSelection } from 'prosemirror-state';
	import { v4 as uuidv4 } from 'uuid';
	import dayjs from '$lib/dayjs';
	import duration from 'dayjs/plugin/duration';
	import relativeTime from 'dayjs/plugin/relativeTime';

	dayjs.extend(duration);
	dayjs.extend(relativeTime);

	import { onDestroy, onMount, tick, getContext, createEventDispatcher } from 'svelte';
	import { writable } from 'svelte/store';
	import type { Writable } from 'svelte/store';

	import { createPicker, getAuthToken } from '$lib/utils/google-drive-picker';
	import { pickAndDownloadFiles } from '$lib/utils/onedrive-file-picker';
	import { KokoroWorker } from '$lib/workers/KokoroWorker';

	const dispatch = createEventDispatcher();

	import {
		type Model,
		mobile,
		settings,
		config,
		voiceCall,
		tools,
		skills,
		machines,
		user as _user,
		embed,
		showTabs,
		showSettings,
		showFileNavDir,
		TTSWorker,
		chatTabRequest,
		visibleControls,
		imageModels,
		videoModels
	} from '$lib/stores';

	import {
		convertHeicToJpeg,
		isHeicImage,
		normalizeImageFile,
		compressImage,
		createMessagesList,
		extractContentFromFile,
		extractCurlyBraceWords,
		extractInputVariables,
		getAge,
		getCurrentDateTime,
		getFormattedDate,
		getFormattedTime,
		getMediaCapability,
		getUserPosition,
		getUserTimezone,
		getWeekday,
		isRasterImageContentType
	} from '$lib/utils';
	import { uploadFile } from '$lib/apis/files';
	import {
		deleteEntry,
		filesystemFile,
		getCwd,
		templatesApi,
		uploadNewFileToMachine,
		uploadToMachine
	} from '$lib/apis/machines';
	import { isSavedChatId } from '$lib/utils/chatId';
	import { generateAutoCompletion } from '$lib/apis';
	import { deleteFileById } from '$lib/apis/files';
	import { getChatById } from '$lib/apis/chats';
	import { getFolderById } from '$lib/apis/folders';
	import { getNoteById } from '$lib/apis/notes';
	import { getSessionUser } from '$lib/apis/auths';

	import { WEBUI_BASE_URL, WEBUI_API_BASE_URL, PASTED_TEXT_CHARACTER_LIMIT } from '$lib/constants';
	import { matchKeybinding, Shortcut } from '$lib/shortcuts';
	import { resolveLocalizedModelName } from '$lib/utils/localizedContent';

	import { createNoteHandler } from '../notes/utils';
	import { getSuggestionRenderer } from '../common/RichTextInput/suggestions';

	import InputMenu from './MessageInput/InputMenu.svelte';
	import VoiceRecording from './MessageInput/VoiceRecording.svelte';
	import ModelSelector from './ModelSelector.svelte';
	import ModelControls from './MessageInput/ModelControls.svelte';

	import ConnectorsModal from './ConnectorsModal.svelte';
	import SkillsModal from './SkillsModal.svelte';

	import RichTextInput from '../common/RichTextInput.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import FileItem from '../common/FileItem.svelte';
	import Image from '../common/Image.svelte';
	import Spinner from '../common/Spinner.svelte';

	import XMark from '../icons/XMark.svelte';
	import GlobeAlt from '../icons/GlobeAlt.svelte';
	import Photo from '../icons/Photo.svelte';
	import VideoCamera from '../icons/VideoCamera.svelte';
	import Wrench from '../icons/Wrench.svelte';
	import ArrowUpLeft from '../icons/ArrowUpLeft.svelte';
	import Cube from '../icons/Cube.svelte';
	import Sparkles from '../icons/Sparkles.svelte';
	import Mic from '../icons/Mic.svelte';

	import InputVariablesModal from './MessageInput/InputVariablesModal.svelte';
	import Voice from '../icons/Voice.svelte';
	import Terminal from '../icons/Terminal.svelte';
	import IntegrationsMenu from './MessageInput/IntegrationsMenu.svelte';
	import MachineMenu from './MessageInput/MachineMenu.svelte';
	import PlusAlt from '../icons/PlusAlt.svelte';
	import Dropdown from '../common/Dropdown.svelte';

	import CommandSuggestionList from './MessageInput/CommandSuggestionList.svelte';
	import Knobs from '../icons/Knobs.svelte';
	import CodeBrackets from '../icons/CodeBrackets.svelte';
	import ValvesModal from '../workspace/common/ValvesModal.svelte';
	import Note from '../icons/Note.svelte';
	import AskUserCard from './AskUserCard.svelte';
	import { goto } from '$app/navigation';
	import InputModal from '../common/InputModal.svelte';
	import Skeleton from './Messages/Skeleton.svelte';
	import Expand from '../icons/Expand.svelte';
	import QueuedMessageItem from './MessageInput/QueuedMessageItem.svelte';
	import TodoList from './Messages/ResponseMessage/TodoList.svelte';
	import StatusDetails from './StatusDetails.svelte';
	import { getChatContext } from '$lib/components/chat/context';
	import { machineIdOf } from '$lib/utils/machines';

	const { models, temporary, getCurrentDirectory } = getChatContext();

	const i18n: any = getContext('i18n');
	export let selectedMachineId: Pick<Writable<string | null>, 'subscribe' | 'set'>;
	export let machineSkills: Writable<any[]>;

	type AskUserPrompt = {
		id?: string;
		show: boolean;
		questions: any[];
		allowOther: boolean;
		timeoutMs: number | null;
		onConfirm: (value: any) => void;
		onCancel: () => void;
	};

	export let onUpload: Function = (e) => {};
	export let onChange: Function = () => {};
	export let typingUsers: { id: string; name: string }[] = [];

	const handleTypingInput = (event: Event) => {
		const input = event.target as HTMLElement;
		if (input.isContentEditable) dispatch('typing', Boolean(input.textContent?.trim()));
	};
	export let onWebSearchToggle: Function = () => {};

	export let createMessagePair: Function;
	export let stopResponse: Function;
	export let compactHandler: Function = () => {};
	export let statusHandler: Function = () => {};
	export let forkHandler: Function | null = null;
	export let chatId = '';
	export let inputId = 'chat-input';
	export let messagesContainerId = 'messages-container';
	export let onTemporaryChange: ((value: boolean) => void) | null = null;
	export let machineContext: MachineContext | null = null;
	export let machineSelectionEnabled = true;
	export let disabled = false;
	export let contextUsage = null;
	export let contextCompactionEnabled = false;
	export let embedded = false;
	export let autofocus = true;
	// Recorded audio goes to the host when given (note chats), otherwise it is attached to the message.
	export let onRecordedAudio: ((file: File) => unknown) | null = null;
	export let callActive = false;
	export let callEnabled = true;

	export let autoScroll = false;
	export let generating = false;
	export let streaming = false;

	export let atSelectedModel: Model | undefined = undefined;
	export let selectedModels: string[];
	export let multipleModels = true;
	export let onModelSelect: (models: string[]) => void = () => {};
	export let chatFiles: any[] = [];
	export let params: Record<string, any> = {};
	export let onParamChange: (key: string, value: unknown) => void = () => {};

	let selectedModelIds = [];
	$: selectedModelIds = atSelectedModel !== undefined ? [atSelectedModel.id] : selectedModels;
	$: hasChatVariables = selectedModelIds.some(
		(modelId) =>
			(($models ?? []).find((model) => model.id === modelId)?.info?.meta?.chat_variables_schema
				?.fields?.length ?? 0) > 0
	);

	export let history;
	export let runIds: string[] | null = null;
	export let askUser: AskUserPrompt = {
		show: false,
		questions: [],
		allowOther: true,
		timeoutMs: null,
		onConfirm: (_value: any) => {},
		onCancel: () => {}
	};

	$: isActive =
		!askUser?.show &&
		((runIds && runIds.length > 0) ||
			(history.currentId && history.messages[history.currentId]?.done != true) ||
			generating);
	const isActiveStore = writable(false);
	$: isActiveStore.set(streaming);
	$: canCompact = !!history?.currentId;
	$: canSide =
		($_user?.role === 'admin' ||
			($_user?.role === 'user' && ($_user.permissions?.chat?.side_chat ?? false))) &&
		!embedded &&
		selectedModels.length === 1 &&
		!!selectedModelIds[0] &&
		!!chatId &&
		!!history?.currentId;
	$: canComments = !!(
		!embedded &&
		$config?.features?.enable_comments &&
		$_user &&
		isSavedChatId(chatId) &&
		!$temporary
	);
	export const openComments = () => {
		if (canComments) showTabs.set('comments');
	};
	$: hasChatContent = history?.currentId
		? createMessagesList(history, history.currentId).some(
				(message) =>
					!!message?.content || !!message?.tool_calls || !!message?.files || !!message?.models
			)
		: false;
	$: canToggleTemporary =
		(!embedded || onTemporaryChange !== null) &&
		!chatId &&
		($_user?.role === 'admin' ||
			($_user?.role === 'user' &&
				($_user?.permissions?.chat?.temporary ?? true) &&
				!($_user?.permissions?.chat?.temporary_enforced ?? false)));

	export let prompt = '';
	export let files: any[] = [];

	export let selectedToolIds: string[] = [];
	export let selectedSkillIds: string[] = [];
	export let selectedFilterIds: string[] = [];

	export let imageGenerationEnabled = false;
	export let selectedImageModelId = '';
	export let videoGenerationEnabled = false;
	export let selectedVideoModelId = '';
	export let webSearchEnabled = false;
	export let codeInterpreterEnabled = false;
	export let toolApprovalMode = 'full';
	export let onToolApprovalModeChange: Function = () => {};

	export let pendingOAuthTools: {
		id: string;
		name?: string;
		serverId: string;
		authType?: string | null;
	}[] = [];
	export let oauthRedirectHandler: Function = () => {};

	let showMachineMenu = false;
	let machineControlsInMenu = false;

	function fitControlLabels(controls: HTMLElement) {
		let frame: number;
		const scheduleMeasure = () => {
			cancelAnimationFrame(frame);
			frame = requestAnimationFrame(() => {
				const labels = controls.querySelectorAll<HTMLElement>('[data-input-label]');
				const directoryControl = controls.querySelector<HTMLElement>(
					'[data-working-directory-control]'
				);
				// Measure all labels together so separate controls cannot compete for the same space.
				for (const label of labels) label.style.display = '';
				if (directoryControl) directoryControl.style.display = '';
				const labelsOverflow = controls.scrollWidth > controls.clientWidth;
				if (labelsOverflow) {
					for (const label of labels) label.style.display = 'none';
				}
				machineControlsInMenu = labelsOverflow && controls.scrollWidth > controls.clientWidth;
				if (machineControlsInMenu && directoryControl) {
					directoryControl.style.display = 'none';
				}
			});
		};
		const observer = new ResizeObserver(scheduleMeasure);
		const observeControls = () => {
			observer.disconnect();
			observer.observe(controls);
			for (const child of controls.children) observer.observe(child);
			scheduleMeasure();
		};
		const mutations = new MutationObserver(observeControls);
		mutations.observe(controls, { childList: true, subtree: true, characterData: true });
		observeControls();

		return {
			destroy() {
				cancelAnimationFrame(frame);
				observer.disconnect();
				mutations.disconnect();
			}
		};
	}

	export let messageQueue: { id: string; prompt: string; files: any[]; error?: string }[] = [];
	export let onQueueSendNow: (id: string) => void = () => {};
	export let onQueueEdit: (id: string) => void = () => {};
	export let onQueueDelete: (id: string) => void = () => {};
	export let onUpdate: (data?: { file?: any }) => void = () => {};
	export let chatTodos = [];

	let inputContent = null;

	let showInputVariablesModal = false;
	let inputVariablesModalCallback = (variableValues) => {};
	let inputVariables = {};
	let inputVariableValues = {};

	let showValvesModal = false;
	let showStatusPanel = false;
	let selectedValvesType = 'tool'; // 'tool' or 'function'
	let selectedValvesItemId = null;
	let showInputMenu = false;
	let inputMenuTab = '';
	let inputMenuCloseOnOutsideClick = true;

	$: if (!showValvesModal) {
		inputMenuCloseOnOutsideClick = true;
	}

	let chatInputDraft: any;
	// Approval mode is persisted in chat parameters and user settings, not input drafts.
	$: chatInputDraft = {
		prompt,
		files: files
			.filter(
				(file) =>
					file.type !== 'image' && !(file.upload instanceof File) && file.status !== 'uploading'
			)
			.map((file) => {
				return {
					...file,
					user: undefined,
					access_grants: undefined
				};
			}),
		selectedToolIds,
		selectedSkillIds,
		selectedFilterIds,
		imageGenerationEnabled,
		selectedImageModelId,
		videoGenerationEnabled,
		selectedVideoModelId,
		webSearchEnabled,
		codeInterpreterEnabled
	};

	$: onChange(chatInputDraft);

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

		const chatInput = document.getElementById(inputId);

		if (chatInput) {
			chatInputElement.replaceVariables(variables);
			focus();
		}
	};

	export const focus = (options: FocusOptions = {}) => {
		if ($mobile || $voiceCall) return;
		chatInputElement?.focus(options);
	};

	export const setText = (text: string = '') => {
		chatInputElement?.setText(text);
		if (autofocus && !$mobile && !$voiceCall) {
			focus();
		}
	};

	export const setTextHandler = async (text?: string, cb?: (text: string) => void) => {
		const chatInput = document.getElementById(inputId);

		if (chatInput) {
			if (text !== '') {
				text = await textVariableHandler(text || '');
			}

			setText(text);

			if (text !== '') {
				text = await inputVariableHandler(text);
			}

			await tick();
			if (cb) await cb(text);
		}
	};

	export const showStatus = async () => {
		showStatusPanel = true;
		await tick();
		focus({ preventScroll: true });
	};

	const getLocalContextUsage = (chatHistory: typeof history, system: string) => {
		if (!chatHistory?.currentId) {
			return null;
		}

		const messages = createMessagesList(chatHistory, chatHistory.currentId);
		if (!messages.length) {
			return null;
		}

		const estimatedTokens = estimateRequestTokens(messages, system);

		return {
			tokens: estimatedTokens,
			estimated_tokens: estimatedTokens,
			threshold: null,
			percent: null,
			breakdown: getContextBreakdown(messages, estimatedTokens),
			source: 'estimated'
		};
	};

	const statusContextUsage = writable<any>(null);
	$: statusContextUsage.set(contextUsage ?? getLocalContextUsage(history, $settings?.system ?? ''));
	const getCommand = () => {
		const chatInput = document.getElementById(inputId);
		let word = '';

		if (chatInput) {
			word = chatInputElement?.getWordAtDocPos();
		}

		return word;
	};

	const replaceCommandWithText = (text) => {
		const chatInput = document.getElementById(inputId);
		if (!chatInput) return;

		chatInputElement?.replaceCommandWithText(text);
	};

	const temporaryHandler = () => {
		if (canToggleTemporary) onTemporaryChange?.(!$temporary);
	};

	const createSkillHandler = async () => {
		prompt = '/skills:create';
		await tick();
		dispatch('submit', prompt);
	};

	const insertTextAtCursor = async (text: string) => {
		const chatInput = document.getElementById(inputId);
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

		const chatInputContainer = document.getElementById(`${inputId}-container`);
		if (chatInputContainer) {
			chatInputContainer.scrollTop = chatInputContainer.scrollHeight;
		}

		await tick();
		if (chatInput) {
			focus({ preventScroll: true });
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

	const replaceSlashRangeWithPrompt = async (editor, range, text: string) => {
		text = await textVariableHandler(text);

		const { state, view } = editor;
		let tr = state.tr;

		if ($settings?.insertPromptAsRichText ?? false) {
			const htmlContent = DOMPurify.sanitize(
				marked
					.parse(text, {
						async: false,
						breaks: true,
						gfm: true
					})
					.trim()
			);
			const tempDiv = document.createElement('div');
			tempDiv.innerHTML = htmlContent;
			const fragment = DOMParser.fromSchema(state.schema).parse(tempDiv);
			const nodesToInsert = [];

			fragment.content.forEach((node) => {
				if (node.type.name === 'paragraph') {
					nodesToInsert.push(...node.content.content);
				} else {
					nodesToInsert.push(node);
				}
			});

			tr = tr.replaceWith(range.from, range.to, nodesToInsert);
			const newPos = range.from + nodesToInsert.reduce((sum, node) => sum + node.nodeSize, 0);
			tr = tr.setSelection(Selection.near(tr.doc.resolve(newPos)));
		} else if (text.includes('\n')) {
			const nodes = text
				.split('\n')
				.map((line, index) =>
					index === 0
						? state.schema.text(line ? line : [])
						: state.schema.nodes.paragraph.create({}, line ? state.schema.text(line) : undefined)
				);
			tr = tr.replaceWith(range.from, range.to, nodes);
			const newPos = nodes.reduce((pos, node) => pos + node.nodeSize, range.from);
			tr = tr.setSelection(TextSelection.near(tr.doc.resolve(newPos)));
		} else {
			tr = tr.replaceWith(range.from, range.to, text !== '' ? state.schema.text(text) : []);
			tr = tr.setSelection(
				state.selection.constructor.near(tr.doc.resolve(range.from + text.length + 1))
			);
		}

		view.dispatch(tr);

		await tick();
		await inputVariableHandler(text);
		await tick();
		focus({ preventScroll: true });
	};

	let command = '';
	export let showCommands = false;
	$: showCommands =
		['/', '#', '@', '$', ':'].includes(command?.charAt(0)) || '\\#' === command?.slice(0, 2);
	let suggestions = null;
	$: atSelectedModelName = resolveLocalizedModelName(atSelectedModel, $i18n.language);

	let showTools = false;
	let showSkills = false;

	let loaded = false;
	let recording = false;
	let audioRecording = false;
	let audioRecordingDisplayMedia = false;

	let isComposing = false;
	// Safari has a bug where compositionend is not triggered correctly #16615
	// when using the virtual keyboard on iOS.
	let compositionEndedAt = -2e8;
	const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);
	function inOrNearComposition(event: Event) {
		if (isComposing) {
			return true;
		}
		// On Safari, ignore one keydown within 500 ms of compositionend so confirming IME text adds no newline.
		// See https://www.stum.de/2016/06/24/handling-ime-events-in-javascript/.
		if (isSafari && Math.abs(event.timeStamp - compositionEndedAt) < 500) {
			compositionEndedAt = -2e8;
			return true;
		}
		return false;
	}

	let chatInputContainerElement;
	let chatInputElement: RichTextInput;
	let modelSelector;

	let filesInputElement;
	let commandsElement;

	let inputFiles;

	let showInputModal = false;
	let showComparison = false;
	let comparisonLoading = false;
	let ComparisonModal: typeof import('../common/DiffEditorModal.svelte').default | null = null;
	// Preserve the previous comparison description in the translation catalogs.
	// $i18n.t('Uses the left working copy as your prompt.');
	let comparisonTarget: {
		chatId: string;
		input: RichTextInput;
		content: string;
	} | null = null;

	const openComparison = async () => {
		if (comparisonLoading) return;
		comparisonLoading = true;
		const target = { chatId, input: chatInputElement };
		try {
			ComparisonModal = (await import('../common/DiffEditorModal.svelte')).default;
			if (!target.input || target.chatId !== chatId || target.input !== chatInputElement) return;
			comparisonTarget = { chatId, input: target.input, content: prompt };
			showComparison = true;
		} catch {
			toast.error($i18n.t('Could not open comparison. Please try again.'));
		} finally {
			comparisonLoading = false;
		}
	};

	const applyComparisonToPrompt = (text: string) => {
		if (
			!chatInputElement ||
			comparisonTarget?.chatId !== chatId ||
			comparisonTarget?.input !== chatInputElement ||
			comparisonTarget?.content !== prompt
		)
			throw new Error($i18n.t('The prompt has changed. Reopen the comparison before applying.'));
		// The editor's literal setter preserves mentions without expanding prompt variables.
		if (text !== comparisonTarget.content) chatInputElement.setText(text);
		void tick().then(() => focus());
	};

	export let dragged = false;
	export let dropzoneId = 'chat-pane';
	let shiftKey = false;

	let user = null;
	export let placeholder = '';

	type ModelCapability =
		| 'vision'
		| 'audio_input'
		| 'video_input'
		| 'file_upload'
		| 'web_search'
		| 'image_generation'
		| 'video_generation'
		| 'code_interpreter'
		| 'terminal'
		| 'builtin_tools';
	type ModelCapabilitiesById = Record<string, Partial<Record<ModelCapability, boolean>>>;

	let modelCapabilitiesById: ModelCapabilitiesById = {};
	$: modelCapabilitiesById = Object.fromEntries(
		($models ?? []).map((model) => [model.id, model.info?.meta?.capabilities ?? {}])
	);

	const getCapableModelIds = (
		modelIds: string[],
		capability: ModelCapability,
		capabilitiesById: ModelCapabilitiesById
	) => modelIds.filter((id) => capabilitiesById[id]?.[capability] ?? true);

	let visionCapableModels = [];
	$: visionCapableModels = getCapableModelIds(selectedModelIds, 'vision', modelCapabilitiesById);

	const isNativeMedia = (contentType: string) => {
		const capability = getMediaCapability(contentType);
		return (
			capability !== null &&
			selectedModelIds.length > 0 &&
			selectedModelIds.every((id) => modelCapabilitiesById[id]?.[capability])
		);
	};

	let fileUploadCapableModels = [];
	$: fileUploadCapableModels = getCapableModelIds(
		selectedModelIds,
		'file_upload',
		modelCapabilitiesById
	);

	let fileUploadEnabled: boolean = true;
	$: fileUploadEnabled =
		(getFilesystemUploadMachine($selectedMachineId, $machines) ||
			fileUploadCapableModels.length === selectedModelIds.length) &&
		($_user?.role === 'admin' || $_user?.permissions?.chat?.file_upload);

	let webSearchCapableModels = [];
	$: webSearchCapableModels = getCapableModelIds(
		selectedModelIds,
		'web_search',
		modelCapabilitiesById
	);

	let imageGenerationCapableModels = [];
	$: imageGenerationCapableModels = getCapableModelIds(
		selectedModelIds,
		'image_generation',
		modelCapabilitiesById
	);

	let videoGenerationCapableModels = [];
	$: videoGenerationCapableModels = getCapableModelIds(
		selectedModelIds,
		'video_generation',
		modelCapabilitiesById
	);

	let codeInterpreterCapableModels = [];
	$: codeInterpreterCapableModels = getCapableModelIds(
		selectedModelIds,
		'code_interpreter',
		modelCapabilitiesById
	);

	// With no machine yet, the menu still shows when the user may create one: it holds New machine.
	let canCreateMachine = false;
	$: if ($config?.features?.enable_tool_servers && $machines && !$machines.some((t) => t.id))
		templatesApi('/connections')
			.then((rows) => (canCreateMachine = rows.length > 0))
			.catch(() => (canCreateMachine = false));
	$: showMachineSelector =
		$config?.features?.enable_tool_servers &&
		(($machines ?? []).some((t) => t.id) || canCreateMachine || !!$selectedMachineId);
	// Otherwise admins still find Machine in the + menu, which explains how to set one up.
	$: showMachineMenuItem = showMachineSelector
		? machineControlsInMenu
		: $config?.features?.enable_tool_servers && $_user?.role === 'admin';

	let canCreateSkill: boolean = false;
	$: canCreateSkill = selectedModelIds.every(
		(id) =>
			(modelCapabilitiesById[id]?.builtin_tools ?? true) &&
			(($models ?? []).find((model) => model.id === id)?.info?.meta?.builtinTools?.skills ?? true)
	);

	let toggleFilters = [];
	$: toggleFilters = (atSelectedModel?.id ? [atSelectedModel.id] : selectedModels)
		.map((id) => (($models ?? []).find((model) => model.id === id) || {})?.filters ?? [])
		.reduce((acc, filters) => acc.filter((f1) => filters.some((f2) => f2.id === f1.id)));

	$: showInputSelections = $settings?.showInputSelections ?? false;

	let showToolsButton = false;
	$: showToolsButton = ($tools ?? []).length > 0;

	// Lazy loading lists every skill to native models, so picking skills changes nothing.
	let showSkillsButton = false;
	$: showSkillsButton =
		(($skills ?? []).some((skill) => skill.is_active) ||
			($machineSkills ?? []).some((skill) => skill.is_active)) &&
		!(
			$config?.features?.enable_skill_lazy_loading &&
			canCreateSkill &&
			selectedModelIds.every(
				(id) =>
					(params?.function_calling ||
						$settings?.params?.function_calling ||
						($models ?? []).find((model) => model.id === id)?.info?.params?.function_calling) !==
					'legacy'
			)
		);

	let showWebSearchButton = false;
	$: showWebSearchButton =
		selectedModelIds.length === webSearchCapableModels.length &&
		$config?.features?.enable_web_search &&
		($_user.role === 'admin' || $_user?.permissions?.features?.web_search);

	let showImageGenerationButton = false;
	$: showImageGenerationButton =
		selectedModelIds.length === imageGenerationCapableModels.length &&
		$config?.features?.enable_image_generation &&
		($_user.role === 'admin' || $_user?.permissions?.features?.image_generation);

	let showVideoGenerationButton = false;
	$: showVideoGenerationButton =
		selectedModelIds.length === videoGenerationCapableModels.length &&
		$config?.features?.enable_video_generation &&
		($_user.role === 'admin' || $_user?.permissions?.features?.video_generation);

	let showCodeInterpreterButton = false;
	$: showCodeInterpreterButton =
		!$selectedMachineId &&
		selectedModelIds.length === codeInterpreterCapableModels.length &&
		$config?.features?.enable_code_interpreter &&
		($_user.role === 'admin' || $_user?.permissions?.features?.code_interpreter);

	let showCallButton = false;
	$: showCallButton =
		($_user?.role === 'admin' || ($_user?.permissions?.chat?.call ?? true)) &&
		(callActive ||
			$config?.audio?.realtime?.enabled ||
			($config?.audio?.stt?.engine !== 'web' &&
				($_user?.role === 'admin' || ($_user?.permissions?.chat?.stt ?? true))));

	$: if (webSearchCapableModels.length < selectedModelIds.length) webSearchEnabled = false;
	$: if (imageGenerationCapableModels.length < selectedModelIds.length)
		imageGenerationEnabled = false;
	$: if (videoGenerationCapableModels.length < selectedModelIds.length)
		videoGenerationEnabled = false;
	$: if (codeInterpreterCapableModels.length < selectedModelIds.length)
		codeInterpreterEnabled = false;
	$: {
		const filterIds = selectedFilterIds.filter((id) =>
			toggleFilters.some((filter: { id: string }) => filter.id === id)
		);
		if (filterIds.length !== selectedFilterIds.length) selectedFilterIds = filterIds;
	}

	// Disable code interpreter when a machine is active (mutually exclusive)
	$: if ($selectedMachineId && codeInterpreterEnabled) {
		codeInterpreterEnabled = false;
	}

	const scrollToBottom = () => {
		const element = document.getElementById(messagesContainerId);
		element?.scrollTo({
			top: element.scrollHeight,
			behavior: 'smooth'
		});
	};

	const screenCaptureHandler = async () => {
		try {
			// Request screen media
			const mediaStream = await navigator.mediaDevices.getDisplayMedia({
				video: { cursor: 'never' },
				audio: false
			});
			// Borrow a video element for the selected screen; this is a one-frame production.
			const video = document.createElement('video');
			video.srcObject = mediaStream;
			// Ensure the video loads without affecting user experience or tab switching
			await video.play();
			// Match the canvas to the video; no surprise cropping in this photo booth.
			const canvas = document.createElement('canvas');
			canvas.width = video.videoWidth;
			canvas.height = video.videoHeight;
			// One frame, please. We are taking a screenshot, not directing a film.
			const context = canvas.getContext('2d');
			context.drawImage(video, 0, 0, canvas.width, canvas.height);
			// Screenshot captured. Stop the tracks before this becomes a live broadcast.
			mediaStream.getTracks().forEach((track) => track.stop());

			// bring back focus to this current tab, so that the user can see the screen capture
			window.focus();

			// Convert the canvas to a Base64 image URL
			const imageUrl = canvas.toDataURL('image/png');
			const blob = await (await fetch(imageUrl)).blob();
			const file = new File([blob], `screen-capture-${Date.now()}.png`, { type: 'image/png' });
			inputFilesHandler([file]);
			// Release the video stream reference; the photo booth is closed.
			video.srcObject = null;
		} catch (error) {
			// Handle any errors (e.g., user cancels screen sharing)
			console.error('Error capturing screen:', error);
		}
	};

	const getFilesystemUploadMachine = (
		selectedId = $selectedMachineId,
		servers: any[] | null = $machines
	) => {
		if (!selectedId) return null;
		return (
			(servers ?? []).find(
				(t: any) => t.id && t.id === selectedId && t.config?.chat_uploads === 'filesystem'
			) ?? null
		);
	};

	const uploadMachineFile = async (fileItem, sessionId: string | null) => {
		fileItem.status = 'uploading';
		fileItem.error = '';
		files = files;
		try {
			const server = getFilesystemUploadMachine(machineIdOf(fileItem));
			const machine = server
				? resolveMachineTarget(machineIdOf(fileItem), $machines ?? [], getAccessToken(), {
						chatId: sessionId,
						modelId: selectedModels[0] ?? null
					})
				: null;
			if (!machine) throw new Error('The attached file’s machine is unavailable.');
			if (fileItem.session_id && fileItem.session_id !== sessionId)
				throw new Error('Attached files must belong to this chat.');
			if (server.scope === 'chat' && !isSavedChatId(sessionId))
				throw new Error('A saved chat is required for this machine');

			// An edited image replaces the copy uploaded before it.
			const previousPath = fileItem.path;
			const directory =
				previousPath?.replace(/[^\\/]+$/, '') ||
				getCurrentDirectory?.(machineIdOf(fileItem)) ||
				(machineContext?.machineId === machineIdOf(fileItem)
					? machineContext?.currentDirectory
					: null) ||
				(await getCwd(machine))?.cwd;
			if (!directory) throw new Error($i18n.t('Could not determine the upload folder.'));
			const uploadedFile =
				previousPath === `${directory}${fileItem.upload.name}`
					? await uploadToMachine(machine, directory, fileItem.upload)
					: await uploadNewFileToMachine(machine, directory, fileItem.upload);
			if (!uploadedFile) throw new Error($i18n.t('Failed to upload file.'));
			if (previousPath && previousPath !== uploadedFile.path)
				await deleteEntry(machine, previousPath);

			fileItem.status = 'uploaded';
			fileItem.session_id = sessionId;
			fileItem.name = uploadedFile.path.split('/').pop() || fileItem.name;
			fileItem.path = uploadedFile.path;
			// An image, recording or video keeps pointing at its Open WebUI copy.
			if (!fileItem.content_type) {
				fileItem.id = uploadedFile.path;
				fileItem.url = uploadedFile.path;
				fileItem.file = uploadedFile;
			}
			fileItem.size = uploadedFile.size ?? fileItem.size;
			delete fileItem.upload;
			showFileNavDir.set(uploadedFile.path);
		} catch (error) {
			fileItem.status = 'error';
			fileItem.error = `${error}`;
			toast.error(fileItem.error);
			return false;
		} finally {
			files = files;
		}
		return true;
	};

	// Put an edited image in its attachment's place, and over its copy on the machine.
	const replaceImage = async (fileItem: any, image: any, upload: File) => {
		const item =
			fileItem.type === 'filesystem'
				? {
						...image,
						type: 'filesystem',
						machine_id: machineIdOf(fileItem),
						session_id: fileItem.session_id,
						path: fileItem.path,
						status: fileItem.status
					}
				: image;
		files = files.map((file) => (file === fileItem ? item : file));
		imageGenerationEnabled = true;
		focus();
		if (item.type !== 'filesystem') return;

		const name = (fileItem.path ?? fileItem.name).replace(/^.*[\\/]/, '');
		// Markup turns any image into a PNG.
		item.name = upload.type === fileItem.content_type ? name : `${name.replace(/\.\w+$/, '')}.png`;
		item.upload = new File([upload], item.name, { type: upload.type });
		if (item.status !== 'pending' && !(await uploadMachineFile(item, item.session_id)))
			files = files.map((file) => (file === item ? image : file));
	};

	export const uploadPendingFiles = async (sessionId: string) => {
		if (!sessionId) return false;
		for (const fileItem of files.filter(
			(item) => item.status === 'pending' && item.upload instanceof File
		)) {
			if (chatId !== sessionId) return false;
			if (!(await uploadMachineFile(fileItem, sessionId))) {
				fileItem.status = 'pending';
				files = files;
				return false;
			}
		}
		return !files.some((item) => item.status === 'pending' && item.upload instanceof File);
	};

	const recordedAudioHandler = async (file: File) => {
		if (onRecordedAudio) await onRecordedAudio(file);
		else await uploadFileHandler(file);
	};

	const recordActions = {
		record: async () => {
			try {
				let stream = await navigator.mediaDevices.getUserMedia({ audio: true }).catch((err) => {
					toast.error(
						$i18n.t(`Permission denied when accessing microphone: {{error}}`, { error: err })
					);
					return null;
				});
				if (stream) {
					stream.getTracks().forEach((track) => track.stop());
					audioRecordingDisplayMedia = false;
					audioRecording = true;
				}
				stream = null;
			} catch {
				toast.error($i18n.t('Permission denied when accessing microphone'));
			}
		},
		captureAudio: () => {
			audioRecordingDisplayMedia = true;
			audioRecording = true;
		}
	};

	// A file's tab offers its context only while the file is still here to be sent
	const attachedFiles = writable<any[]>([]);
	$: attachedFiles.set(files);
	onDestroy(() => {
		attachedFiles.set([]);
		if ($embed?.file?.attachedFiles === attachedFiles) embed.set(null);
	});

	const uploadFileHandler = async (file, process = true, itemData = {}) => {
		if ($_user?.role !== 'admin' && !($_user?.permissions?.chat?.file_upload ?? true)) {
			toast.error($i18n.t('You do not have permission to upload files.'));
			return null;
		}

		const filesystemUploadMachine = getFilesystemUploadMachine();

		if (!filesystemUploadMachine && fileUploadCapableModels.length !== selectedModelIds.length) {
			toast.error($i18n.t('Model(s) do not support file upload'));
			return null;
		}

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
			itemId: tempItemId,
			// Stamp the user's default upload mode so the sent payload carries it;
			// the per-file toggle in FileContextSwitch can still override it afterwards.
			...($settings?.defaultUploadContext === 'full' ? { context: 'full' } : {}),
			...itemData
		};

		if (fileItem.size == 0) {
			toast.error($i18n.t('You cannot upload an empty file.'));
			return null;
		}

		files = [...files, fileItem];

		if (filesystemUploadMachine) {
			fileItem.type = 'filesystem';
			fileItem.upload = file;
			fileItem.machine_id = $selectedMachineId;
			// Images, and media the models take as is, are also saved to Open WebUI, which sends them to the model.
			if (isRasterImageContentType(file.type) || isNativeMedia(file.type)) {
				try {
					const uploadedMedia = await uploadFile(getAccessToken(), file, null, false);
					if (!uploadedMedia) throw new Error($i18n.t('Failed to upload file.'));
					fileItem.id = uploadedMedia.id;
					fileItem.url = uploadedMedia.id;
					fileItem.file = uploadedMedia;
					fileItem.content_type = uploadedMedia.meta?.content_type || file.type;
				} catch (error) {
					toast.error(`${error}`);
					files = files.filter((item) => item?.itemId !== tempItemId);
					return;
				}
			}
			fileItem.session_id = chatId || null;
			if (!chatId && filesystemUploadMachine.scope === 'chat') {
				fileItem.status = 'pending';
				files = files;
				return;
			}

			if (!(await uploadMachineFile(fileItem, fileItem.session_id))) {
				files = files.filter((item) => item?.itemId !== tempItemId);
			}
			onUpdate({ file: fileItem });
			return;
		}

		if (!$temporary) {
			try {
				// If the file is an audio file, provide the language for STT.
				let metadata = null;
				if (
					(file.type.startsWith('audio/') || file.type.startsWith('video/')) &&
					$settings?.audio?.stt?.language
				) {
					metadata = {
						language: $settings?.audio?.stt?.language
					};
				}

				// During the file upload, file content is automatically extracted.
				// Media every selected model takes as is needs no transcript.
				const uploadedFile = await uploadFile(
					getAccessToken(),
					file,
					metadata,
					process && !isNativeMedia(file.type)
				);

				if (uploadedFile) {
					console.log('File upload completed:', {
						id: uploadedFile.id,
						name: fileItem.name,
						collection: uploadedFile?.meta?.collection_name
					});

					if (uploadedFile.error) {
						console.warn('File upload warning:', uploadedFile.error);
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
					fileItem.status = 'error';
					fileItem.error = $i18n.t('Failed to upload file.');
					files = files.filter((item) => item?.itemId !== tempItemId);
				}
			} catch (e) {
				fileItem.status = 'error';
				fileItem.error = `${e}`;
				toast.error(`${e}`);
				files = files.filter((item) => item?.itemId !== tempItemId);
			} finally {
				onUpdate({ file: fileItem });
			}
		} else {
			// If temporary chat is enabled, we just add the file to the list without uploading it.

			const content = await extractContentFromFile(file).catch((error) => {
				toast.error(
					$i18n.t('Failed to extract content from the file: {{error}}', { error: error })
				);
				return null;
			});

			if (content === null) {
				fileItem.status = 'error';
				fileItem.error = $i18n.t('Failed to extract content from the file.');
				files = files.filter((item) => item?.itemId !== tempItemId);
				onUpdate({ file: fileItem });
				return null;
			} else {
				console.log('Extracted content from file:', {
					name: file.name,
					size: file.size,
					content: content
				});

				fileItem.status = 'uploaded';
				fileItem.type = 'text';
				fileItem.content = content;
				fileItem.id = uuidv4(); // Temporary ID for the file

				files = files;
				onUpdate({ file: fileItem });
			}
		}
	};

	const inputFilesHandler = async (inputFiles) => {
		console.log('Input files handler called with:', inputFiles);

		if (
			($config?.file?.max_count ?? null) !== null &&
			files.length + inputFiles.length > $config?.file?.max_count
		) {
			toast.error(
				$i18n.t(`You can only chat with a maximum of {{maxCount}} file(s) at a time.`, {
					maxCount: $config?.file?.max_count
				})
			);
			return;
		}

		inputFiles.forEach(async (file) => {
			console.log('Processing file:', {
				name: file.name,
				type: file.type,
				size: file.size,
				extension: file.name.split('.').at(-1)
			});

			if (
				($config?.file?.max_size ?? null) !== null &&
				file.size > ($config?.file?.max_size ?? 0) * 1024 * 1024
			) {
				console.log('File exceeds max size limit:', {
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
			if (isRasterImageContentType(file['type']) || isHeicImage(file)) {
				if (visionCapableModels.length === 0) {
					toast.error($i18n.t('Selected model(s) do not support image inputs'));
					return;
				}

				const compressImageHandler = async (imageUrl, settings = {}, config = {}) => {
					// Quick shortcut so we don’t do unnecessary work.
					const settingsCompression = settings?.imageCompression ?? false;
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

				const imageFile = isHeicImage(file)
					? await convertHeicToJpeg(file).catch(() => null)
					: file;
				if (!imageFile) {
					toast.error($i18n.t('Failed to read file'));
					return;
				}

				let reader = new FileReader();

				reader.onload = async (event) => {
					let imageUrl = event.target.result;

					// Compress the image if settings or config require it
					imageUrl = await compressImageHandler(imageUrl, $settings, $config);

					if ($temporary) {
						files = [
							...files,
							{
								type: 'image',
								url: imageUrl
							}
						];
					} else {
						const blob = await (await fetch(imageUrl)).blob();
						const compressedFile = new File([blob], imageFile.name, { type: imageFile.type });

						uploadFileHandler(compressedFile, false);
					}
				};

				reader.readAsDataURL(imageFile);
			} else {
				uploadFileHandler(file);
			}
		});
	};

	const createNote = async () => {
		if (inputContent?.md.trim() === '' && inputContent?.html.trim() === '') {
			toast.error($i18n.t('Cannot create an empty note.'));
			return;
		}

		const res = await createNoteHandler(
			dayjs().locale($i18n.language).format('YYYY-MM-DD'),
			inputContent?.md,
			inputContent?.html
		);

		if (res) {
			// The draft has become a note; session storage can stop keeping a spare.
			sessionStorage.removeItem('chat-input');
			goto(`/notes/${res.id}`);
		}
	};

	const isAttachmentDrop = (event: DragEvent) => {
		if (!(event.target instanceof Element)) return false;
		// Areas with their own file drop, like a folder's Knowledge list, keep what lands on them.
		if (event.target.closest('[data-file-drop-target]')) return false;
		const composer = event.target.closest('[data-composer-id]');
		if (composer) return composer.getAttribute('data-composer-id') === inputId;
		// Files can land anywhere in this chat's dropzone. Sidebar items still target
		// the composer so dragging a chat into a split panel keeps working.
		return event.dataTransfer?.types.includes('Files') ?? false;
	};
	const onDragOver = (e: DragEvent) => {
		if (!isAttachmentDrop(e)) {
			dragged = false;
			return;
		}
		e.preventDefault();

		// Check if a file or a sidebar chat/folder item is being dragged.
		// Use a custom MIME type to distinguish intentional drags from SortableJS reorder drags
		// (e.g. Notes, Workspace, pinned Models), which also set 'text/plain'.
		if (
			e.dataTransfer?.types?.includes('Files') ||
			e.dataTransfer?.types?.includes('application/x-machine-file') ||
			e.dataTransfer?.types?.includes('application/x-open-webui-drag')
		) {
			dragged = true;
			if (e.dataTransfer?.types.includes('application/x-machine-file'))
				e.dataTransfer.dropEffect = 'copy';
		} else {
			dragged = false;
		}
	};

	const onDragLeave = (e: DragEvent) => {
		if ((e.currentTarget as HTMLElement)?.contains(e.relatedTarget as Node)) {
			return;
		}
		dragged = false;
	};

	const onDrop = async (e: DragEvent) => {
		if (!isAttachmentDrop(e)) return;
		e.preventDefault();
		const machineFiles = e.dataTransfer?.getData('application/x-machine-file');
		if (machineFiles) {
			e.stopPropagation();
			dragged = false;
			try {
				if ($_user?.role !== 'admin' && !($_user?.permissions?.chat?.file_upload ?? true))
					throw new Error($i18n.t('You do not have permission to upload files.'));
				const entries = JSON.parse(machineFiles);
				if (
					!Array.isArray(entries) ||
					entries.some(
						(entry) =>
							!entry ||
							typeof entry.path !== 'string' ||
							!entry.path ||
							typeof entry.name !== 'string' ||
							typeof machineIdOf(entry) !== 'string' ||
							!machineIdOf(entry) ||
							(entry.session_id !== null && typeof entry.session_id !== 'string')
					)
				)
					throw new Error($i18n.t('Invalid file attachment.'));
				const attachments = entries.map((entry) =>
					filesystemFile(entry, machineIdOf(entry)!, entry.session_id)
				);
				const existing = files.filter((file) => file.type === 'filesystem');
				const machineId = machineIdOf(existing[0]) ?? machineIdOf(attachments[0]);
				if (attachments.some((file) => machineIdOf(file) !== machineId))
					throw new Error($i18n.t('Attached files must belong to this chat and the same machine.'));
				const additions = attachments.filter(
					(file, index) =>
						!existing.some((item) => (item.path ?? item.url ?? item.id) === file.path) &&
						attachments.findIndex((item) => item.path === file.path) === index
				);
				if (
					$config?.file?.max_count != null &&
					files.length + additions.length > $config.file.max_count
				)
					throw new Error(
						$i18n.t('You can only chat with a maximum of {{maxCount}} file(s) at a time.', {
							maxCount: $config.file.max_count
						})
					);
				files = [...files, ...additions];
			} catch (error) {
				toast.error(error instanceof Error ? error.message : String(error));
			}
			return;
		}

		// Check if the dropped data is a sidebar chat, folder, note, or model item
		const textData = e.dataTransfer?.getData('text/plain');
		if (textData) {
			try {
				const data = JSON.parse(textData);
				if (data.type === 'chat' && data.id) {
					// Fetch the chat title so the attachment arrives with a name tag.
					const chat = await getChatById(getAccessToken(), data.id);
					if (chat) {
						const chatItem = {
							type: 'chat',
							id: chat.id,
							name: chat.title,
							collection_name: '',
							status: 'processed'
						};
						if (!files.find((f) => f.id === chatItem.id)) {
							files = [...files, chatItem];
						}
					}
					dragged = false;
					e.stopPropagation();
					return;
				} else if (data.type === 'folder' && data.id) {
					// Fetch the folder name; an ID alone makes a poor introduction.
					const folder = await getFolderById(getAccessToken(), data.id);
					if (folder) {
						const folderItem = {
							type: 'folder',
							id: folder.id,
							name: folder.name,
							status: 'processed'
						};
						if (!files.find((f) => f.id === folderItem.id)) {
							files = [...files, folderItem];
						}
					}
					dragged = false;
					e.stopPropagation();
					return;
				} else if (data.type === 'note' && data.id) {
					// Fetch the note title before introducing it to the conversation.
					const note = await getNoteById(getAccessToken(), data.id);
					if (note) {
						const noteItem = {
							type: 'note',
							id: note.id,
							name: note.title,
							status: 'processed'
						};
						if (!files.find((f) => f.id === noteItem.id)) {
							files = [...files, noteItem];
						}
					}
					dragged = false;
					e.stopPropagation();
					return;
				} else if (data.type === 'model' && data.id) {
					// Find the model from the store and set as @-selected model
					const model = ($models ?? []).find((m) => m.id === data.id);
					if (model) {
						atSelectedModel = model;
					}
					dragged = false;
					e.stopPropagation();
					return;
				}
			} catch (_) {
				// Not valid JSON — fall through to file handling
			}
		}

		if (e.dataTransfer?.files) {
			const inputFiles = Array.from(e.dataTransfer?.files);
			if (inputFiles && inputFiles.length > 0) {
				console.log(inputFiles);
				inputFilesHandler(inputFiles);
			}
		}

		dragged = false;
	};

	const onKeyDown = (e: KeyboardEvent) => {
		if (e.key === 'Shift') {
			shiftKey = true;
		}

		if (
			$settings?.keyboardShortcuts !== false &&
			(recording ||
				(document.activeElement?.closest('[data-composer-id]')?.getAttribute('data-composer-id') ??
					'chat-input') === inputId) &&
			matchKeybinding(e) === Shortcut.TOGGLE_DICTATION
		) {
			e.preventDefault();
			if (recording) {
				// Confirm and stop recording
				document
					.getElementById(
						inputId === 'chat-input'
							? 'confirm-recording-button'
							: `${inputId}-confirm-recording-button`
					)
					?.click();
			} else {
				// Start recording (same logic as voice-input-button click)
				document
					.getElementById(
						inputId === 'chat-input' ? 'voice-input-button' : `${inputId}-voice-input-button`
					)
					?.click();
			}
			return;
		}

		if (e.key === 'Escape') {
			console.log('Escape');
			dragged = false;
		}
	};

	const onKeyUp = (e: KeyboardEvent) => {
		if (e.key === 'Shift') {
			shiftKey = false;
		}
	};

	const onFocus = () => {};

	const onBlur = () => {
		shiftKey = false;
	};

	onMount(() => {
		suggestions = [
			{
				char: '@',
				render: getSuggestionRenderer(CommandSuggestionList, {
					modelId: () => selectedModels[0] ?? null,
					i18n,
					selectedMachineId,
					machineSkills,
					fileUploadEnabled: () => fileUploadEnabled,
					onSelect: (e) => {
						const { type, data } = e;

						if (type === 'model') {
							atSelectedModel = data;
						}

						chatInputElement?.focus({ preventScroll: true });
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
						} else if (type === 'filesystem') {
							const path = data.path ?? data.url ?? data.id;
							if (
								!path ||
								files.find((f) => f.type === 'filesystem' && (f.path ?? f.url ?? f.id) === path)
							) {
								return;
							}
							files = [
								...files,
								{
									...data,
									type: 'filesystem',
									id: path,
									path,
									url: path,
									name: data.name,
									size: data.size,
									status: 'processed'
								}
							];
						} else {
							if (files.find((f) => f.url === data || f.name === data)) {
								return;
							}
							onUpload(e);
						}
					}
				})
			},
			{
				char: '/',
				command: ({ editor, range, props }) => {
					if (props?.type === 'prompt') {
						void replaceSlashRangeWithPrompt(editor, range, props.content ?? '');
						return;
					}

					if (
						[
							'compact',
							'fork',
							'status',
							'comments',
							'record',
							'side',
							'model',
							'compare',
							'settings',
							'temporary',
							'skills:create'
						].includes(props?.id)
					) {
						editor.chain().focus().deleteRange(range).run();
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
					modelId: () => selectedModels[0] ?? null,
					i18n,
					selectedMachineId,
					machineSkills,
					canCompact: () => !!history?.currentId && contextCompactionEnabled,
					compactDisabled: isActiveStore,
					canStatus: () => !!history?.currentId,
					canComments: () => canComments,
					canSide: () => canSide,
					canFork: () =>
						!!forkHandler &&
						!!history?.currentId &&
						!$temporary &&
						($_user?.role === 'admin' || ($_user?.permissions?.chat?.import ?? true)),
					forkDisabled: isActiveStore,
					canTemporary: () => canToggleTemporary,
					hasChatContent: hasChatContent,
					canCreateSkill: () => canCreateSkill,
					temporaryEnabled: () => $temporary === true,
					contextUsage: statusContextUsage,
					onCompact: compactHandler,
					onStatus: statusHandler,
					onComments: openComments,
					onRecord: () => recordActions.record(),
					onSide: () => {
						if (!canSide) return;
						chatTabRequest.set({ parentChatId: chatId, prompt: '' });
						showTabs.set('chat');
					},
					onFork: () => forkHandler?.(),
					onModel: () => modelSelector?.open(),
					onCompare: openComparison,
					onSettings: () => showSettings.set(true),
					onTemporary: temporaryHandler,
					onCreateSkill: createSkillHandler,
					onSelect: (e) => {
						const { type, data } = e;

						if (type === 'model') {
							atSelectedModel = data;
						}

						chatInputElement?.focus({ preventScroll: true });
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
						} else {
							if (files.find((f) => f.url === data || f.name === data)) {
								return;
							}
							onUpload(e);
						}
					}
				})
			},
			{
				char: '#',
				render: getSuggestionRenderer(CommandSuggestionList, {
					modelId: () => selectedModels[0] ?? null,
					i18n,
					selectedMachineId,
					machineSkills,
					fileUploadEnabled: () => fileUploadEnabled,
					onSelect: (e) => {
						const { type, data } = e;

						if (type === 'model') {
							atSelectedModel = data;
						}

						chatInputElement?.focus({ preventScroll: true });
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
						} else {
							if (files.find((f) => f.url === data || f.name === data)) {
								return;
							}
							onUpload(e);
						}
					}
				})
			},
			{
				char: '$',
				render: getSuggestionRenderer(CommandSuggestionList, {
					modelId: () => selectedModels[0] ?? null,
					i18n,
					selectedMachineId,
					machineSkills,
					onSelect: (e) => {
						chatInputElement?.focus({ preventScroll: true });
					},

					insertTextHandler: insertTextAtCursor,
					onUpload: () => {}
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
					modelId: () => selectedModels[0] ?? null,
					i18n,
					selectedMachineId,
					machineSkills,
					onSelect: (e) => {
						chatInputElement?.focus({ preventScroll: true });
					},

					insertTextHandler: insertTextAtCursor,
					onUpload: () => {}
				})
			}
		];
		loaded = true;

		window.setTimeout(() => {
			if (autofocus && !$mobile && !$voiceCall) {
				const chatInput = document.getElementById(inputId);
				chatInput?.focus();
			}
		}, 0);

		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);

		window.addEventListener('focus', onFocus);
		window.addEventListener('blur', onBlur);

		let isDestroyed = false;
		let dropzoneElement: HTMLElement | null = null;
		const initialize = async () => {
			await tick();
			if (isDestroyed) return;

			dropzoneElement = document.getElementById(dropzoneId);
			if (dropzoneElement) {
				dropzoneElement.addEventListener('dragover', onDragOver, true);
				dropzoneElement.addEventListener('drop', onDrop, true);
				dropzoneElement.addEventListener('dragleave', onDragLeave);
			}
		};
		initialize();

		return () => {
			isDestroyed = true;

			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);

			window.removeEventListener('focus', onFocus);
			window.removeEventListener('blur', onBlur);

			if (dropzoneElement) {
				dropzoneElement.removeEventListener('dragover', onDragOver, true);
				dropzoneElement.removeEventListener('drop', onDrop, true);
				dropzoneElement.removeEventListener('dragleave', onDragLeave);
			}
		};
	});
</script>

{#if showComparison && ComparisonModal}
	<svelte:component
		this={ComparisonModal}
		bind:show={showComparison}
		title={$i18n.t('Compare text')}
		initialContent={comparisonTarget?.content ?? ''}
		applyLabel={$i18n.t('Use in prompt')}
		applyDescription={$i18n.t('Uses the proposed revision as your prompt.')}
		discardMessage={$i18n.t(
			'Your comparison changes will be discarded. Your prompt will stay unchanged.'
		)}
		onApply={applyComparisonToPrompt}
	/>
{/if}

<ConnectorsModal
	bind:show={showTools}
	{selectedToolIds}
	onConnect={(id) =>
		oauthRedirectHandler({ id, serverId: id.split(':').at(-1), authType: 'mcp' }, chatInputDraft)}
/>
<SkillsModal bind:show={showSkills} {selectedSkillIds} {machineSkills} />

<InputVariablesModal
	bind:show={showInputVariablesModal}
	variables={inputVariables}
	onSave={inputVariablesModalCallback}
/>

<ValvesModal
	bind:show={showValvesModal}
	userValves={true}
	type={selectedValvesType}
	id={selectedValvesItemId ?? null}
	on:save={async () => {
		await tick();
	}}
	on:close={() => {
		inputMenuCloseOnOutsideClick = true;
	}}
/>

<InputModal
	bind:show={showInputModal}
	oninput={handleTypingInput}
	bind:value={prompt}
	bind:inputContent
	onChange={(content) => {
		chatInputElement?.setContent(content?.json ?? null);
	}}
	onClose={async () => {
		await tick();
		focus();
	}}
/>

{#if loaded}
	<div class="w-full">
		<div class=" mx-auto inset-x-0 bg-transparent flex justify-center">
			<div
				class="flex flex-col px-3 {($settings?.widescreenMode ?? null)
					? 'max-w-full'
					: 'max-w-[58rem]'} w-full"
			>
				<div class="relative">
					{#if typingUsers.length > 0}
						<div
							class="absolute -top-7 inset-x-0 pointer-events-none select-none bg-linear-to-t from-base-0 dark:from-base-900 to-transparent pb-2.5"
						>
							<div class="text-xs px-1 mt-1.5 flex items-center gap-1.5">
								<Skeleton size="xs" />
								<div class="min-w-0 truncate">
									<span class="font-normal text-base-1000 dark:text-base-0">
										{typingUsers.map((user) => user.name).join(', ')}
									</span>
									{typingUsers.length === 1 ? $i18n.t('is typing...') : $i18n.t('are typing...')}
								</div>
							</div>
						</div>
					{/if}
					{#if autoScroll === false && history?.currentId}
						<div
							class=" absolute -top-12 start-0 end-0 flex justify-center z-30 pointer-events-none"
						>
							<button
								aria-label={$i18n.t('Scroll to bottom')}
								class=" bg-base-0 border border-base-100 dark:border-none dark:bg-base-0/20 p-1.5 rounded-full pointer-events-auto"
								on:click={() => {
									autoScroll = true;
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
			</div>
		</div>

		<div class="bg-transparent">
			<div
				class="{($settings?.widescreenMode ?? null)
					? 'max-w-full'
					: 'max-w-[58rem]'} px-2 mx-auto inset-x-0"
			>
				<div class="">
					<input
						bind:this={filesInputElement}
						bind:files={inputFiles}
						type="file"
						hidden
						multiple
						on:change={async () => {
							if (inputFiles && inputFiles.length > 0) {
								const _inputFiles = Array.from(inputFiles);
								inputFilesHandler(_inputFiles);
							} else {
								toast.error($i18n.t(`File not found.`));
							}

							filesInputElement.value = '';
						}}
					/>

					<!-- pb-2 matches the form's gap-1.5 + mb-0.5 below the composer card. -->
					<div class={recording || audioRecording ? 'pb-2' : 'hidden'}>
						<div class={recording ? '' : 'hidden'}>
							<VoiceRecording
								confirmButtonId={inputId === 'chat-input'
									? 'confirm-recording-button'
									: `${inputId}-confirm-recording-button`}
								bind:recording
								onCancel={async () => {
									recording = false;

									await tick();
									focus({ preventScroll: true });
								}}
								onConfirm={async (data) => {
									const { text, filename } = data;

									recording = false;

									await tick();
									await insertTextAtCursor(`${text}`);
									await tick();
									focus({ preventScroll: true });

									if ($settings?.speechAutoSend ?? false) {
										dispatch('submit', prompt);
									}
								}}
							/>
						</div>
						{#if audioRecording}
							<VoiceRecording
								confirmButtonId={`${inputId}-confirm-audio-recording-button`}
								bind:recording={audioRecording}
								transcribe={false}
								displayMedia={audioRecordingDisplayMedia}
								echoCancellation={false}
								noiseSuppression={false}
								onCancel={() => {
									audioRecording = false;
								}}
								onConfirm={async (data) => {
									audioRecording = false;
									if (data?.file) await recordedAudioHandler(data.file);
								}}
							/>
						{/if}
					</div>
					<form
						class="w-full flex flex-col gap-1.5 {recording || audioRecording ? 'hidden' : ''}"
						on:submit|preventDefault={() => {
							dispatch('submit', prompt);
						}}
					>
						<button
							id={inputId === 'chat-input'
								? 'generate-message-pair-button'
								: `${inputId}-generate-message-pair-button`}
							type="button"
							aria-label={$i18n.t('Generate message pair')}
							class="hidden generate-message-pair-button"
							on:click={() => createMessagePair(prompt)}
						/>

						{#if askUser?.show}
							<div class="mx-1">
								{#key askUser.id}
									{@const activeAskUser = askUser}
									<AskUserCard
										show={askUser.show}
										questions={askUser.questions}
										allowOther={askUser.allowOther}
										timeoutMs={askUser.timeoutMs}
										on:confirm={(e) => {
											activeAskUser.onConfirm(e.detail);
										}}
										on:cancel={() => {
											activeAskUser.onCancel();
										}}
									/>
								{/key}
							</div>
						{/if}

						<!-- Task list display -->
						{#if isActive && chatTodos.length > 0}
							<div class="mx-1">
								<TodoList todos={chatTodos} />
							</div>
						{/if}

						<!-- Queued messages display -->
						{#if messageQueue.length > 0}
							<div
								class="mb-1 mx-2 py-0.5 px-1.5 rounded-2xl bg-base-0 dark:bg-base-900/60 border border-base-100 dark:border-base-800/50 overflow-x-hidden overflow-y-auto max-h-[25vh]"
							>
								{#each messageQueue as queuedMessage (queuedMessage.id)}
									<QueuedMessageItem
										id={queuedMessage.id}
										content={queuedMessage.prompt}
										error={queuedMessage.error ?? ''}
										files={queuedMessage.files}
										onSendNow={onQueueSendNow}
										onEdit={onQueueEdit}
										onDelete={onQueueDelete}
									/>
								{/each}
							</div>
						{/if}

						{#if showStatusPanel}
							<div class="mx-1 rounded-2xl bg-base-0 text-xs dark:bg-base-900">
								<div class="flex items-center justify-between px-3 py-1.5">
									<div class="flex items-center gap-1.5 text-xs text-base-700 dark:text-base-300">
										<span>{$i18n.t('Status')}</span>
									</div>

									<button
										type="button"
										class="text-xs text-base-400 transition-colors hover:text-base-600 dark:hover:text-base-300"
										on:click={() => {
											showStatusPanel = false;
										}}
									>
										{$i18n.t('Close')}
									</button>
								</div>

								<div class="px-3 pb-2">
									<StatusDetails
										contextUsage={$statusContextUsage}
										queuedCount={messageQueue.length}
										todoCount={chatTodos.length}
										{chatId}
										showContextDetails={false}
									/>
								</div>
							</div>
						{/if}

						<div
							id={inputId === 'chat-input' ? 'message-input-container' : `${inputId}-wrapper`}
							data-composer-id={inputId}
							inert={disabled && !isActive}
							class="flex-1 flex flex-col relative w-full shadow-[0_6px_24px_-4px_rgba(0,0,0,0.1)] rounded-3xl border {$temporary
								? 'border-dashed border-base-300/70 dark:border-base-700/70'
								: ' border-base-200/60 dark:border-base-800/40'} {($settings?.highContrastMode ??
							false)
								? 'focus-within:outline focus-within:outline-2 focus-within:-outline-offset-2 focus-within:outline-blue-500 [&_.ProseMirror:focus-visible]:outline-none!'
								: ''} {disabled && !isActive
								? 'opacity-60'
								: ''} transition px-0.5 bg-base-0/80 dark:bg-[color-mix(in_oklab,var(--color-base-850)_55%,var(--color-base-900))]/90 backdrop-blur-md dark:text-base-100"
							dir={$settings?.chatDirection === 'auto' ? undefined : $settings?.chatDirection}
						>
							{#if atSelectedModel !== undefined}
								<div class="px-2.5 pt-2.5 text-start w-full flex flex-col z-10">
									<div class="flex items-center justify-between w-full">
										<div class="ps-[0.0625rem] flex items-center gap-2 text-sm dark:text-base-500">
											<img
												alt={$i18n.t('model profile')}
												class="size-3.5 max-w-[1.75rem] object-cover rounded"
												src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${($models ?? []).find((model) => model.id === atSelectedModel.id).id}&lang=${$i18n.language}&v=${($models ?? []).find((model) => model.id === atSelectedModel.id)?.info?.updated_at}`}
											/>
											<div class="translate-y-[0.5px]">
												<span class="">{atSelectedModelName}</span>
											</div>
										</div>
										<div>
											<button
												class="flex items-center dark:text-base-500"
												aria-label={$i18n.t('Remove Selected Model')}
												on:click={() => {
													atSelectedModel = undefined;
													focus();
												}}
											>
												<XMark />
											</button>
										</div>
									</div>
								</div>
							{/if}

							{#if files.length > 0}
								<div class="mx-2 mt-2 pb-1 flex items-center flex-wrap gap-1.5">
									{#each files as file, fileIdx}
										{#if file.type === 'image' || isRasterImageContentType(file?.content_type)}
											{@const fileUrl =
												file.url.startsWith('data') || file.url.startsWith('http')
													? file.url
													: `${WEBUI_API_BASE_URL}/files/${file.url}${file?.content_type ? '/content' : ''}`}
											<div class=" relative group">
												<div class="relative flex items-center">
													<Image
														src={fileUrl}
														alt=""
														imageClassName=" size-10 rounded-xl object-cover"
														mask={file.file?.meta?.data?.mask
															? `${WEBUI_API_BASE_URL}/files/${file.file.meta.data.mask}/content`
															: ''}
														onEdit={(image, upload) => replaceImage(file, image, upload)}
													/>
													{#if selectedModelIds.length !== visionCapableModels.length}
														<Tooltip
															className=" absolute top-1 start-1"
															content={$i18n.t('{{ models }}', {
																models: selectedModelIds
																	.filter((id) => !visionCapableModels.includes(id))
																	.join(', ')
															})}
														>
															<svg
																xmlns="http://www.w3.org/2000/svg"
																viewBox="0 0 24 24"
																fill="currentColor"
																aria-hidden="true"
																class="size-4 fill-yellow-300"
															>
																<path
																	fill-rule="evenodd"
																	d="M9.401 3.003c1.155-2 4.043-2 5.197 0l7.355 12.748c1.154 2-.29 4.5-2.599 4.5H4.645c-2.309 0-3.752-2.5-2.598-4.5L9.4 3.003ZM12 8.25a.75.75 0 0 1 .75.75v3.75a.75.75 0 0 1-1.5 0V9a.75.75 0 0 1 .75-.75Zm0 8.25a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Z"
																	clip-rule="evenodd"
																/>
															</svg>
														</Tooltip>
													{/if}
												</div>
												<div class=" absolute -top-1 -end-1">
													<button
														class=" bg-base-0 text-base-1000 border border-base-0 rounded-full {($settings?.highContrastMode ??
														false)
															? ''
															: 'hover-reveal transition'}"
														type="button"
														aria-label={$i18n.t('Remove file')}
														on:click={() => {
															files.splice(fileIdx, 1);
															files = files;
															focus();
														}}
													>
														<svg
															xmlns="http://www.w3.org/2000/svg"
															viewBox="0 0 20 20"
															fill="currentColor"
															aria-hidden="true"
															class="size-4"
														>
															<path
																d="M6.28 5.22a.75.75 0 00-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 101.06 1.06L10 11.06l3.72 3.72a.75.75 0 101.06-1.06L11.06 10l3.72-3.72a.75.75 0 00-1.06-1.06L10 8.94 6.28 5.22z"
															/>
														</svg>
													</button>
												</div>
											</div>
										{:else}
											<!-- A chat tab that has not started has no tab of its own to open beside -->
											<FileItem
												item={file}
												name={file.name}
												type={file.type}
												size={file?.size}
												loading={file.status === 'uploading'}
												dismissible={true}
												edit={true}
												small={true}
												modal={['file', 'collection'].includes(file?.type)}
												chatId={embedded && !chatId ? null : chatId}
												tabOptions={{
													attachedFiles,
													onAttachmentChange: () => (files = files)
												}}
												on:dismiss={async () => {
													// Remove from UI state
													files.splice(fileIdx, 1);
													files = files;
													focus();
												}}
												on:click={() => {
													console.log(file);
												}}
											/>
										{/if}
									{/each}
								</div>
							{/if}

							<div class="px-2 relative">
								{#if prompt.split('\n').length > 2}
									<button
										type="button"
										class="absolute top-2.5 end-3 z-20 p-1 rounded-lg hover:bg-base-100/50 dark:hover:bg-base-800/50"
										aria-label={$i18n.t('Expand input')}
										on:click={() => {
											showInputModal = true;
										}}
									>
										<Expand />
									</button>
								{/if}

								<div
									class="scrollbar-hidden rtl:text-right ltr:text-left bg-transparent dark:text-base-100 outline-hidden w-full pb-0.5 px-1 resize-none h-fit max-h-96 overflow-auto {files.length ===
									0
										? atSelectedModel !== undefined
											? 'pt-1'
											: 'pt-2'
										: ''}"
									id={`${inputId}-container`}
									on:input={handleTypingInput}
								>
									{#if suggestions}
										{#key $settings?.richTextInput ?? true}
											{#key $settings?.showFormattingToolbar ?? false}
												<RichTextInput
													bind:this={chatInputElement}
													id={inputId}
													editable={!showInputModal}
													onChange={(content) => {
														prompt = content.md;
														inputContent = content;
														command = getCommand();
													}}
													json={true}
													richText={$settings?.richTextInput ?? true}
													messageInput={true}
													{autofocus}
													followUpSuggestion={!generating &&
													history?.messages?.[history?.currentId]?.role === 'assistant' &&
													history?.messages?.[history?.currentId]?.done
														? (history.messages[history.currentId].followUps?.[0] ?? '')
														: ''}
													showFormattingToolbar={$settings?.showFormattingToolbar ?? false}
													floatingMenuPlacement={'top-start'}
													insertPromptAsRichText={$settings?.insertPromptAsRichText ?? false}
													shiftEnter={!($settings?.ctrlEnterToSend ?? false) &&
														!$mobile &&
														!(
															'ontouchstart' in window ||
															navigator.maxTouchPoints > 0 ||
															navigator.msMaxTouchPoints > 0
														)}
													placeholder={placeholder ? placeholder : $i18n.t('Send a Message')}
													largeTextAsFile={($settings?.largeTextAsFile ?? false) && !shiftKey}
													autocomplete={$config?.features?.enable_autocomplete_generation &&
														($settings?.promptAutocomplete ?? false)}
													generateAutoCompletion={async (text) => {
														if (selectedModelIds.length === 0 || !selectedModelIds.at(0)) {
															return null;
														}

														const res = await generateAutoCompletion(
															getAccessToken(),
															selectedModelIds.at(0),
															text,
															history?.currentId
																? createMessagesList(history, history.currentId)
																: null,
															'general'
														).catch((error) => {
															console.log(error);

															return null;
														});

														console.log(res);
														return res;
													}}
													{suggestions}
													oncompositionstart={() => (isComposing = true)}
													oncompositionend={(e) => {
														compositionEndedAt = e.timeStamp;
														isComposing = false;
													}}
													on:keydown={async (e) => {
														e = e.detail.event;
														if (e.isComposing || e.keyCode === 229) return;

														const isCtrlPressed = e.ctrlKey || e.metaKey; // metaKey is for Cmd key on Mac
														const suggestionsContainerElement =
															document.getElementById('suggestions-container');

														if (e.key === 'Escape') {
															stopResponse();
														}

														if (prompt === '' && e.key == 'ArrowUp') {
															e.preventDefault();

															const userMessageElement = [
																...(document
																	.getElementById(messagesContainerId)
																	?.getElementsByClassName('user-message') ?? [])
															]?.at(-1);

															if (userMessageElement) {
																userMessageElement.scrollIntoView({ block: 'center' });
																const editButton = [
																	...userMessageElement.getElementsByClassName(
																		'edit-user-message-button'
																	)
																]?.at(-1);

																editButton?.click();
															}
														}

														if (!suggestionsContainerElement) {
															if (
																!$mobile ||
																!(
																	'ontouchstart' in window ||
																	navigator.maxTouchPoints > 0 ||
																	navigator.msMaxTouchPoints > 0
																)
															) {
																if (inOrNearComposition(e)) {
																	return;
																}

																// Uses keyCode '13' for Enter key for chinese/japanese keyboards.
																//
																// Depending on the user's settings, it will send the message
																// either when Enter is pressed or when Ctrl+Enter is pressed.
																const enterPressed =
																	($settings?.ctrlEnterToSend ?? false)
																		? (e.key === 'Enter' || e.keyCode === 13) &&
																			isCtrlPressed &&
																			!e.shiftKey
																		: (e.key === 'Enter' || e.keyCode === 13) && !e.shiftKey;

																if (enterPressed) {
																	e.preventDefault();
																	if (prompt !== '' || files.length > 0) {
																		dispatch('submit', prompt);
																	}
																}
															}
														}

														if (
															$settings?.keyboardShortcuts !== false &&
															matchKeybinding(e) === Shortcut.CLEAR_INPUT_SELECTIONS
														) {
															console.log('Escape');
															atSelectedModel = undefined;
															selectedToolIds = [];
															selectedFilterIds = [];

															webSearchEnabled = false;
															imageGenerationEnabled = false;
															videoGenerationEnabled = false;
															codeInterpreterEnabled = false;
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
																			const file = new File(
																				[blob],
																				`Pasted_Text_${Date.now()}.txt`,
																				{
																					type: 'text/plain'
																				}
																			);

																			await uploadFileHandler(file, true, { context: 'full' });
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
										{/key}
									{/if}
								</div>
							</div>

							<div class=" flex justify-between mt-0.5 mb-2 mx-0.5 max-w-full" dir="ltr">
								<div class="ms-1 self-end flex items-center">
									<InputMenu
										bind:show={showInputMenu}
										bind:tab={inputMenuTab}
										closeOnOutsideClick={inputMenuCloseOnOutsideClick}
										{chatId}
										bind:files
										selectedModels={selectedModelIds}
										fileUploadCapableModels={getFilesystemUploadMachine(
											$selectedMachineId,
											$machines
										)
											? selectedModelIds
											: fileUploadCapableModels}
										{visionCapableModels}
										{toolApprovalMode}
										{onToolApprovalModeChange}
										{recordActions}
										{screenCaptureHandler}
										{inputFilesHandler}
										uploadFilesHandler={() => {
											filesInputElement.click();
										}}
										uploadGoogleDriveHandler={async () => {
											try {
												const maxCount = $config?.file?.max_count ?? null;
												const filesData = await createPicker(
													maxCount !== null ? Math.max(1, maxCount - files.length) : undefined
												);
												if (filesData) {
													await inputFilesHandler(filesData.files);
													for (const error of filesData.errors) {
														toast.error(
															$i18n.t('Error accessing Google Drive: {{error}}', { error })
														);
													}
												} else {
													console.log('No files were selected from Google Drive');
												}
											} catch (error) {
												console.error('Google Drive Error:', error);
												toast.error(
													$i18n.t('Error accessing Google Drive: {{error}}', {
														error: error.message
													})
												);
											}
										}}
										uploadOneDriveHandler={async (authorityType) => {
											try {
												const maxCount = $config?.file?.max_count ?? null;
												const filesData = await pickAndDownloadFiles(
													authorityType,
													maxCount !== null ? Math.max(1, maxCount - files.length) : undefined
												);
												if (filesData) {
													await inputFilesHandler(filesData.files);
													for (const error of filesData.errors) {
														toast.error($i18n.t('Error accessing OneDrive: {{error}}', { error }));
													}
												} else {
													console.log('No files were selected from OneDrive');
												}
											} catch (error) {
												console.error('OneDrive Error:', error);
												toast.error(
													$i18n.t('Error accessing OneDrive: {{error}}', {
														error: error.message
													})
												);
											}
										}}
										{onUpload}
										onClose={async () => {
											await tick();

											if (!$mobile && document.activeElement === document.body) {
												const chatInput = document.getElementById(inputId);
												chatInput?.focus();
											}
										}}
									>
										<button
											type="button"
											id="input-menu-button"
											class="bg-transparent hover:bg-base-100/40 text-base-700 dark:text-base-0 dark:hover:bg-base-800/40 rounded-full size-[1.875rem] flex justify-center items-center outline-hidden focus:outline-hidden shrink-0"
											aria-label={$i18n.t('More')}
										>
											<PlusAlt className="size-5" />
										</button>

										<svelte:fragment slot="terminal">
											{#if showMachineMenuItem}
												{#if inputMenuTab === ''}
													<div class="h-px mx-1 my-1 bg-base-100 dark:bg-base-800"></div>
												{/if}
												<MachineMenu
													{selectedMachineId}
													modelId={selectedModels[0] ?? null}
													inMenu
													bind:tab={inputMenuTab}
													{chatId}
													bind:machineContext
													locked={isActive || !machineSelectionEnabled}
												/>
											{/if}
										</svelte:fragment>

										<!-- Retired menu label: keep its translation. {$i18n.t('Integrations')} -->
										<svelte:fragment slot="integrations">
											{#if showWebSearchButton || showImageGenerationButton || showVideoGenerationButton || showCodeInterpreterButton || showToolsButton || showSkillsButton || (toggleFilters && toggleFilters.length > 0)}
												<IntegrationsMenu
													divider={!showMachineMenuItem}
													{selectedMachineId}
													{machineSkills}
													bind:show={showInputMenu}
													bind:tab={inputMenuTab}
													selectedModels={selectedModelIds}
													{toggleFilters}
													{showWebSearchButton}
													{showImageGenerationButton}
													{showVideoGenerationButton}
													{showCodeInterpreterButton}
													{showSkillsButton}
													bind:selectedToolIds
													bind:selectedSkillIds
													bind:selectedFilterIds
													bind:webSearchEnabled
													bind:imageGenerationEnabled
													bind:selectedImageModelId
													bind:videoGenerationEnabled
													bind:selectedVideoModelId
													bind:codeInterpreterEnabled
													oauthRedirectHandler={(tool: {
														id: string;
														serverId: string;
														authType?: string | null;
													}) => oauthRedirectHandler(tool, chatInputDraft)}
													{onWebSearchToggle}
													onShowValves={(e) => {
														const { type, id } = e;
														selectedValvesType = type;
														selectedValvesItemId = id;
														showValvesModal = true;
														inputMenuCloseOnOutsideClick = false;
													}}
												/>
											{/if}
										</svelte:fragment>
									</InputMenu>

									<div
										aria-hidden="true"
										class="flex self-center w-[0.0625rem] h-4 mx-1 bg-base-200/50 dark:bg-base-800/50 shrink-0"
									></div>

									{#if hasChatVariables}
										<Tooltip content={$i18n.t('Chat Variables')} placement="top">
											<button
												type="button"
												id="chat-variables-button"
												class="bg-transparent hover:bg-base-100 text-base-700 dark:text-base-0 dark:hover:bg-base-800 rounded-full size-[1.875rem] flex justify-center items-center outline-hidden focus:outline-hidden shrink-0"
												aria-label={$i18n.t('Chat Variables')}
												on:click={() => {
													dispatch('chatVariables');
												}}
											>
												<CodeBrackets className="size-4.5" strokeWidth="1.5" />
											</button>
										</Tooltip>
									{/if}
								</div>

								<div
									use:fitControlLabels
									class="flex flex-1 items-center min-w-0 overflow-x-auto scrollbar-none"
								>
									{#if selectedModelIds.length === 1 && ($models ?? []).find((m) => m.id === selectedModelIds[0])?.has_user_valves && ($_user?.role === 'admin' || ($_user?.permissions?.chat?.valves ?? true))}
										<div class="ms-1 flex gap-1.5 shrink-0">
											<Tooltip content={$i18n.t('Valves')} placement="top">
												<button
													type="button"
													id="model-valves-button"
													aria-label={$i18n.t('Valves')}
													class="bg-transparent hover:bg-base-100 text-base-700 dark:text-base-0 dark:hover:bg-base-800 rounded-full size-[1.875rem] flex justify-center items-center outline-hidden focus:outline-hidden"
													on:click={() => {
														selectedValvesType = 'function';
														selectedValvesItemId = selectedModelIds[0]?.split('.')[0];
														showValvesModal = true;
													}}
												>
													<Knobs className="size-4" strokeWidth="1.5" />
												</button>
											</Tooltip>
										</div>
									{/if}

									<div class="ms-1 flex gap-1.5 shrink-0">
										{#if showInputSelections && (selectedToolIds ?? []).length > 0 && $visibleControls['chat.selected_tools']}
											<Tooltip
												content={$i18n.t('{{COUNT}} Available Tools', {
													COUNT: (selectedToolIds ?? []).length
												})}
											>
												<button
													class="translate-y-[0.5px] px-1 flex gap-1 items-center text-base-600 dark:text-base-300 hover:text-base-700 dark:hover:text-base-200 rounded-lg self-center transition"
													aria-label={$i18n.t('Available Tools')}
													type="button"
													on:click={() => {
														showTools = !showTools;
													}}
												>
													<Wrench className="size-4" strokeWidth="1.75" />

													<span data-input-label class="text-sm">
														{(selectedToolIds ?? []).length}
													</span>
												</button>
											</Tooltip>
										{/if}

										{#if showInputSelections && showSkillsButton && (selectedSkillIds ?? []).length > 0 && $visibleControls['chat.selected_skills']}
											<Tooltip
												content={$i18n.t('{{COUNT}} Available Skills', {
													COUNT: (selectedSkillIds ?? []).length
												})}
											>
												<button
													class="translate-y-[0.5px] px-1 flex gap-1 items-center text-base-600 dark:text-base-300 hover:text-base-700 dark:hover:text-base-200 rounded-lg self-center transition"
													aria-label={$i18n.t('Available Skills')}
													type="button"
													on:click={() => {
														showSkills = !showSkills;
													}}
												>
													<Cube className="size-4" strokeWidth="1.75" />

													<span data-input-label class="text-sm">
														{(selectedSkillIds ?? []).length}
													</span>
												</button>
											</Tooltip>
										{/if}

										{#each selectedFilterIds as filterId (filterId)}
											{@const filter = toggleFilters.find((f) => f.id === filterId)}
											{#if showInputSelections && filter && $visibleControls['chat.selected_filters']}
												<Tooltip
													content={resolveLocalizedFunction(
														filter,
														$localizedFunctions,
														$i18n.language
													)}
													placement="top"
												>
													<button
														on:click|preventDefault={() => {
															if (
																filter?.has_user_valves &&
																($_user?.role === 'admin' ||
																	($_user?.permissions?.chat?.valves ?? true))
															) {
																selectedValvesType = 'function';
																selectedValvesItemId = filterId;
																showValvesModal = true;
															} else {
																selectedFilterIds = selectedFilterIds.filter(
																	(id) => id !== filterId
																);
															}
														}}
														type="button"
														class="group p-[0.375rem] flex gap-1.5 items-center text-sm rounded-full transition-colors duration-300 focus:outline-hidden max-w-full overflow-hidden {selectedFilterIds.includes(
															filterId
														)
															? 'text-sky-500 dark:text-sky-300 bg-sky-50 hover:bg-sky-100 dark:bg-sky-400/10 dark:hover:bg-sky-600/10 border border-sky-200/40 dark:border-sky-500/20'
															: 'bg-transparent text-base-600 dark:text-base-300 hover:bg-base-50 dark:hover:bg-base-800 '} capitalize"
													>
														{#if filter?.icon}
															<div class="size-4 items-center flex justify-center">
																<img
																	src={filter.icon}
																	class="size-3.5 {filter.icon.includes('data:image/svg')
																		? 'dark:invert-[80%]'
																		: ''}"
																	style="fill: currentColor;"
																	alt={resolveLocalizedFunction(
																		filter,
																		$localizedFunctions,
																		$i18n.language
																	)}
																/>
															</div>
														{:else}
															<Sparkles className="size-4" strokeWidth="1.75" />
														{/if}
														<!-- svelte-ignore a11y-click-events-have-key-events -->
														<!-- svelte-ignore a11y-no-static-element-interactions -->
														<div
															class="hidden group-hover:block"
															on:click={(e) => {
																e.stopPropagation();
																e.preventDefault();
																selectedFilterIds = selectedFilterIds.filter(
																	(id) => id !== filterId
																);
															}}
														>
															<XMark className="size-4" strokeWidth="1.75" />
														</div>
													</button>
												</Tooltip>
											{/if}
										{/each}

										{#if showInputSelections && webSearchEnabled && showWebSearchButton && $visibleControls['chat.selected_web_search']}
											<Tooltip content={$i18n.t('Web Search')} placement="top">
												<button
													aria-label={$i18n.t('Web Search')}
													aria-pressed={webSearchEnabled}
													on:click|preventDefault={() => (webSearchEnabled = !webSearchEnabled)}
													type="button"
													class="group p-[0.375rem] flex gap-1.5 items-center text-sm rounded-full transition-colors duration-300 focus:outline-hidden max-w-full overflow-hidden {webSearchEnabled ||
													($settings?.webSearch ?? false) === 'always'
														? ' text-sky-500 dark:text-sky-300 bg-sky-50 hover:bg-sky-100 dark:bg-sky-400/10 dark:hover:bg-sky-600/10 border border-sky-200/40 dark:border-sky-500/20'
														: 'bg-transparent text-base-600 dark:text-base-300 hover:bg-base-50 dark:hover:bg-base-800 '}"
												>
													<GlobeAlt className="size-4" strokeWidth="1.75" />
												</button>
											</Tooltip>
										{/if}

										{#if showInputSelections && imageGenerationEnabled && showImageGenerationButton && $visibleControls['chat.selected_image_generation']}
											<Tooltip
												content={$imageModels?.find((model) => model.id === selectedImageModelId)
													?.name ?? $i18n.t('Image')}
												placement="top"
											>
												<button
													aria-label={$i18n.t('Image')}
													aria-pressed={imageGenerationEnabled}
													on:click|preventDefault={() =>
														(imageGenerationEnabled = !imageGenerationEnabled)}
													type="button"
													class="group p-[0.375rem] flex gap-1.5 items-center text-sm rounded-full transition-colors duration-300 focus:outline-hidden max-w-full overflow-hidden {imageGenerationEnabled
														? ' text-sky-500 dark:text-sky-300 bg-sky-50 hover:bg-sky-100 dark:bg-sky-400/10 dark:hover:bg-sky-700/10 border border-sky-200/40 dark:border-sky-500/20'
														: 'bg-transparent text-base-600 dark:text-base-300 hover:bg-base-50 dark:hover:bg-base-800 '}"
												>
													<Photo className="size-4" strokeWidth="1.75" />
												</button>
											</Tooltip>
										{/if}

										{#if showInputSelections && videoGenerationEnabled && showVideoGenerationButton && $visibleControls['chat.selected_video_generation']}
											<Tooltip
												content={$videoModels?.find((model) => model.id === selectedVideoModelId)
													?.name ?? $i18n.t('Video')}
												placement="top"
											>
												<button
													aria-label={$i18n.t('Video')}
													aria-pressed={videoGenerationEnabled}
													on:click|preventDefault={() =>
														(videoGenerationEnabled = !videoGenerationEnabled)}
													type="button"
													class="group p-[0.375rem] flex gap-1.5 items-center text-sm rounded-full transition-colors duration-300 focus:outline-hidden max-w-full overflow-hidden {videoGenerationEnabled
														? ' text-sky-500 dark:text-sky-300 bg-sky-50 hover:bg-sky-100 dark:bg-sky-400/10 dark:hover:bg-sky-700/10 border border-sky-200/40 dark:border-sky-500/20'
														: 'bg-transparent text-base-600 dark:text-base-300 hover:bg-base-50 dark:hover:bg-base-800 '}"
												>
													<VideoCamera className="size-4" strokeWidth="1.75" />
												</button>
											</Tooltip>
										{/if}

										{#if showInputSelections && codeInterpreterEnabled && showCodeInterpreterButton && $visibleControls['chat.selected_code_interpreter']}
											<Tooltip content={$i18n.t('Code Interpreter')} placement="top">
												<button
													aria-label={codeInterpreterEnabled
														? $i18n.t('Disable Code Interpreter')
														: $i18n.t('Enable Code Interpreter')}
													aria-pressed={codeInterpreterEnabled}
													on:click|preventDefault={() =>
														(codeInterpreterEnabled = !codeInterpreterEnabled)}
													type="button"
													class=" group p-[0.375rem] flex gap-1.5 items-center text-sm transition-colors duration-300 max-w-full overflow-hidden {codeInterpreterEnabled
														? ' text-sky-500 dark:text-sky-300 bg-sky-50 hover:bg-sky-100 dark:bg-sky-400/10 dark:hover:bg-sky-700/10 border border-sky-200/40 dark:border-sky-500/20'
														: 'bg-transparent text-base-600 dark:text-base-300 hover:bg-base-50 dark:hover:bg-base-800 '} {($settings?.highContrastMode ??
													false)
														? 'm-1'
														: 'focus:outline-hidden rounded-full'}"
												>
													<Terminal className="size-3.5" strokeWidth="2" />
												</button>
											</Tooltip>
										{/if}

										<!-- Keep this instance mounted to measure the full labels even while the controls are in the menu. -->
										{#if showMachineSelector}
											<div data-machine-controls class="flex items-center gap-1.5 shrink-0">
												<MachineMenu
													{selectedMachineId}
													modelId={selectedModels[0] ?? null}
													bind:show={showMachineMenu}
													{chatId}
													bind:machineContext
													locked={isActive || !machineSelectionEnabled}
												/>
											</div>
										{/if}

										{#each pendingOAuthTools as pendingTool (pendingTool.id)}
											<Tooltip content={$i18n.t('Click to connect')} placement="top">
												<button
													aria-label={`${$i18n.t('Click to connect')}: ${pendingTool.name}`}
													on:click|preventDefault={() => {
														oauthRedirectHandler(pendingTool, chatInputDraft);
													}}
													type="button"
													class="flex h-[1.875rem] min-w-0 max-w-full translate-y-[0.0625rem] items-center self-center gap-1 bg-transparent px-1 text-[0.8125rem] leading-none text-base-600 transition-colors duration-150 hover:text-base-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-base-400 dark:text-base-300 dark:hover:text-base-100 dark:focus-visible:outline-base-500"
												>
													<span class="truncate">{pendingTool.name}</span>
													<ArrowUpLeft className="size-3 shrink-0 rotate-90" strokeWidth="1.5" />
												</button>
											</Tooltip>
										{/each}
									</div>
								</div>

								<div class="self-end flex space-x-1 me-1 min-w-0 gap-[0.03125rem]">
									{#if $models !== null}
										<div
											class="flex min-w-0 {showMachineSelector
												? 'max-w-[7.5rem]'
												: 'max-w-[10rem]'} items-center sm:max-w-[13rem]"
										>
											<ModelSelector
												bind:this={modelSelector}
												multipleEnabled={multipleModels}
												bind:selectedModels
												{onModelSelect}
												showSetDefault={!history?.currentId}
												placement="auto"
												align="end"
												triggerClassName="items-center gap-1.5 rounded-lg ps-2 pe-1.5 py-1 text-[0.8125rem] font-normal text-base-600 transition-colors duration-100 hover:bg-base-50/40 hover:text-base-700 dark:text-base-300 dark:hover:bg-base-800/40 dark:hover:text-base-200"
											/>
										</div>
									{/if}
									<ModelControls
										selectedModels={selectedModelIds}
										bind:chatFiles
										bind:params
										{onParamChange}
									/>

									{#if isActive && (history.messages[history.currentId]?.user_id ?? $_user?.id) === $_user?.id && prompt === '' && files.length === 0}
										<div class=" flex items-center">
											<Tooltip content={$i18n.t('Stop')}>
												<button
													aria-label={$i18n.t('Stop')}
													class="bg-base-0 hover:bg-base-100 text-base-800 dark:bg-base-700 dark:text-base-0 dark:hover:bg-base-800 transition rounded-full p-[0.3125rem]"
													on:click={(e) => {
														stopResponse();
														if (e.detail === 0) focus();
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
										{#if !history?.currentId || history.messages[history.currentId]?.done == true}
											{#if $_user?.role === 'admin' || ($_user?.permissions?.chat?.stt ?? true)}
												<!-- {$i18n.t('Record voice')} -->
												<Tooltip content={$i18n.t('Dictate')}>
													<button
														id={inputId === 'chat-input'
															? 'voice-input-button'
															: `${inputId}-voice-input-button`}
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
										{/if}

										{#if callEnabled && !embedded && prompt === '' && files.length === 0 && showCallButton}
											<div class=" flex items-center">
												<!-- {$i18n.t('Call')} -->
												<Tooltip
													content={callActive ? $i18n.t('Call in progress') : $i18n.t('Voice mode')}
												>
													<button
														class=" bg-base-1000 text-base-0 hover:bg-base-900 dark:bg-base-0 dark:text-base-1000 dark:hover:bg-base-100 transition rounded-full p-[0.3125rem] self-center"
														class:call-active={callActive}
														type="button"
														on:click={async () => {
															if (callActive) {
																voiceCall.set(true);
																showTabs.set('voice');
																return;
															}
															if (selectedModels.length > 1) {
																toast.error($i18n.t('Select only one model to call'));

																return;
															}

															if ($config?.audio?.realtime?.enabled) {
																voiceCall.set(true);
																showTabs.set(true);
																return;
															}

															// check if user has access to getUserMedia
															try {
																let stream = await navigator.mediaDevices.getUserMedia({
																	audio: true
																});
																// If the user grants the permission, proceed to show the call overlay

																if (stream) {
																	const tracks = stream.getTracks();
																	tracks.forEach((track) => track.stop());
																}

																stream = null;

																if ($settings.audio?.tts?.engine === 'browser-kokoro') {
																	// If the user has not initialized the TTS worker, initialize it
																	if (!$TTSWorker) {
																		await TTSWorker.set(
																			new KokoroWorker({
																				dtype: $settings.audio?.tts?.engineConfig?.dtype ?? 'fp32'
																			})
																		);

																		await $TTSWorker.init();
																	}
																}

																voiceCall.set(true);
																showTabs.set(true);
															} catch (err) {
																// If the user denies the permission or an error occurs, show an error message
																toast.error(
																	$i18n.t('Permission denied when accessing media devices')
																);
															}
														}}
														aria-label={callActive
															? $i18n.t('Return to call')
															: $i18n.t('Voice mode')}
													>
														<Voice className="size-5" strokeWidth="2.5" />
													</button>
												</Tooltip>
											</div>
										{:else}
											<div class=" flex items-center">
												<!-- Preserve the former upload label for i18n extraction: $i18n.t('Waiting for upload...') -->
												<Tooltip content={$i18n.t('Send message')}>
													<button
														id={inputId === 'chat-input'
															? 'send-message-button'
															: `${inputId}-send-message-button`}
														aria-label={$i18n.t('Send message')}
														class="{!(prompt === '' && files.length === 0)
															? 'bg-base-1000 text-base-0 hover:bg-base-900 dark:bg-base-0 dark:text-base-1000 dark:hover:bg-base-100 '
															: 'text-base-0 bg-base-200 dark:text-base-900 dark:bg-base-700 disabled'} transition rounded-full p-[0.3125rem] self-center"
														type="submit"
														disabled={prompt === '' && files.length === 0}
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
									{/if}
								</div>
							</div>
						</div>

						{#if $config?.license_metadata?.input_footer}
							<div class=" text-xs text-base-500 text-center line-clamp-1 marked">
								{@html DOMPurify.sanitize(
									marked($config?.license_metadata?.input_footer, { async: false })
								)}
							</div>
						{:else}
							<div class="mb-0.5" />
						{/if}
					</form>
				</div>
			</div>
		</div>
	</div>
{/if}

<style>
	.call-active {
		box-shadow:
			0 0 8px 2px rgb(0 0 0 / 0.25),
			0 0 20px 4px rgb(0 0 0 / 0.15);
	}

	:global(.dark) .call-active {
		box-shadow:
			0 0 8px 2px rgb(255 255 255 / 0.4),
			0 0 20px 4px rgb(255 255 255 / 0.25);
	}
</style>
