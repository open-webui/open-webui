<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	export let modelId: string | null = null;
	export let target: MachineTarget | null | undefined = undefined;
	import { resolveMachineTarget } from '$lib/apis/machines';
	import { readDroppedFiles, type DroppedEntry } from '$lib/utils/drop';
	import type { MachineContext } from '$lib/types';
	import type { MachineTarget } from '$lib/apis/machines';
	import { gitRequest, type GitStatus, type GitFile } from '$lib/apis/machines/git';
	import { watchMachineFiles } from '$lib/apis/machines/events';
	import { reverseGitDiff } from './Messages/diff';
	import FileGitDiff from './FileNav/FileGitDiff.svelte';
	import CloneRepository from './FileNav/CloneRepository.svelte';
	import { gitTreePath, gitTreeStatus } from './FileNav/gitTreeStatus';
	import { filesystemFile, type FilesystemFile } from '$lib/apis/machines';
	import { autoUpdate, computePosition, flip, offset, shift } from '@floating-ui/dom';
	import ArrowRight from '$lib/components/icons/ArrowRight.svelte';
	import { toast } from 'svelte-sonner';
	import { getContext, onMount, onDestroy, tick } from 'svelte';
	import type { Readable } from 'svelte/store';
	import type { i18n as I18n } from 'i18next';
	import {
		machines,
		settings,
		showFileNavPath,
		showFileNavDir,
		selectedFolder,
		selectedMachineId
	} from '$lib/stores';
	import {
		getCwd,
		getMachineFeatures,
		getFileMatches,
		listFiles,
		readFile,
		downloadFileBlob,
		downloadFilePreview,
		archiveFromMachine,
		uploadToMachine,
		createDirectory,
		deleteEntry,
		moveEntry,
		type FileEntry,
		type MachineContentMatch,
		type MachineFileMatch,
		type MachineFileRoot,
		type MachineCwd
	} from '$lib/apis/machines';
	import { isFolderSessionId, isSavedChatId, isTemporaryChatId } from '$lib/utils/chatId';
	import { copyToClipboard, toPreviewBlob } from '$lib/utils';
	import { normalizeDocumentTargetPage } from '$lib/utils/documentPreview';

	import Spinner from '../common/Spinner.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import ConfirmDialog from '../common/ConfirmDialog.svelte';
	import Dropdown from '../common/Dropdown.svelte';
	import DropdownMenu from '../common/DropdownMenu.svelte';

	import FileNavToolbar from './FileNav/FileNavToolbar.svelte';
	import FilePreview from './FileNav/FilePreview.svelte';
	import CommentFilePreview from './FileNav/CommentFilePreview.svelte';
	import { supportsComments } from '$lib/utils/comments/types';
	import FileComparisonModal from './FileNav/FileComparisonModal.svelte';
	import FileEntryRow from './FileNav/FileEntryRow.svelte';
	import Icon from './FileNav/Icon.svelte';
	import FileTypeIcon from './FileNav/FileTypeIcon.svelte';
	import FileGridIcon from './FileNav/FileGridIcon.svelte';
	import BulkActionBar from './FileNav/BulkActionBar.svelte';
	import TerminalDock from './TerminalDock.svelte';
	import { machineIdOf } from '$lib/utils/machines';
	import { announce } from '$lib/utils/announce';

	// Directory and preview state belong to this tab, including its machine connection.
	let savedPath = '/';
	// savedPath is only a placeholder until a directory has loaded.
	let savedPathLoaded = false;
	$: folderDirectory =
		!onSelectDirectory &&
		(!chatId || isFolderSessionId(chatId)) &&
		machineIdOf($selectedFolder?.data) === effectiveMachineId
			? $selectedFolder.data.working_directory
			: null;
	let savedFileRoot: MachineFileRoot | null = null;
	const treeExpandedCache = new Map<string, string[]>();
	const treeContentsCache = new Map<string, [string, FileEntry[]][]>();

	const i18n = getContext<Readable<I18n>>('i18n');
	// Dynamic keys for i18next-parser.
	// $i18n.t('Editor')
	// Keep the error fallback discoverable by the i18n extractor.
	// t('Unknown error')

	export let initialView: any = null;
	export let onViewChange: ((view: any) => void) | null = null;
	export let onFileSaved: ((content: string) => void) | null = null;
	let viewRestored = !initialView;
	let lastView: any = null;
	export const captureView = () => {
		// The editor is gone after teardown; a fresh capture would drop its unsaved edit.
		if (disposed) return lastView;
		const view =
			!viewRestored && initialView
				? initialView
				: {
						directory: currentPath,
						selectedFile,
						expanded: [...expandedDirs],
						preview: (commentPreviewRef ?? filePreviewRef)?.captureView(),
						dirty: dirty || saving,
						scrollTop: viewerRoot?.scrollTop ?? 0
					};
		lastView = {
			...view,
			isHome: homeDirectory !== null && asDirectoryPath(view.directory) === homeDirectory
		};
		return lastView;
	};
	const restoreView = async () => {
		if (disposed || viewRestored || !initialView) return;
		const view = initialView;
		if (view.preview?.kind === 'xlsx' && selectedFile === view.selectedFile) {
			await tick();
			await commentPreviewRef?.restoreView(view.preview);
		} else if (view.preview && selectedFile === view.selectedFile) {
			diskChanged = view.preview.dirty && fileContent !== view.preview.baseText;
			await tick();
			await filePreviewRef?.restoreView(
				view.preview.dirty || view.preview.baseText === fileContent
					? view.preview
					: { ...view.preview, text: fileContent ?? '', editor: undefined }
			);
		}
		for (const path of view.expanded ?? []) {
			if (disposed) return;
			if (!expandedDirs.has(path)) await toggleExpand(path);
		}
		if (viewerRoot) viewerRoot.scrollTop = view.scrollTop ?? 0;
		viewRestored = true;
	};

	export let overlay = false;
	export let active = true;
	export let gitStatus: GitStatus | null = null;
	export let gitTarget: MachineTarget | null = null;
	export let gitDiffMode: 'unified' | 'split' = 'unified';
	export let gitHideWhitespace = false;
	export let machineId: string | null = null;
	export let initialFile: { path: string; page?: number | null } | null = null;
	export let initialDirectory: string | null = null;
	export let onSelectDirectory: ((path: string) => void) | null = null;
	// Rows are costly to draw.
	let seen = false;
	$: if (active) seen = true;
	let showCloneRepository = false;
	let gitAvailable = false;
	let cloneSupportVersion = 0;
	async function checkCloneSupport(
		machine: MachineTarget | null,
		session: string | null,
		enabled: boolean
	) {
		const version = ++cloneSupportVersion;
		gitAvailable = false;
		showCloneRepository = false;
		if (!machine || !enabled) return;
		const features = await getMachineFeatures(machine);
		if (!disposed && version === cloneSupportVersion) gitAvailable = features.git === true;
	}
	$: void checkCloneSupport(selectedMachine, chatId, !!onSelectDirectory);
	export let manageFileRequests = true;
	export let showTerminalDock = true;
	export let onOpenFile: ((path: string, page?: number | null) => void) | null = null;
	export let onBrowseDirectory: ((path: string) => void) | null = null;
	export let onFilesMoved: (() => void) | null = null;
	$: effectiveMachineId = machineId ?? $selectedMachineId;

	export let chatId: string | null = null;
	export let machineContext: MachineContext | null = null;
	export let onAskFile: ((instruction: string, file: FilesystemFile) => Promise<void>) | null =
		null;
	let viewerRoot: HTMLDivElement;
	let fileAsk: {
		text: string;
		location?: string;
		anchor: Range | HTMLElement;
	} | null = null;
	// Keep typing from invalidating the keyed selection and remounting the input.
	let fileAskInput = '';
	let usingFileAsk = false;
	let selectingWithPointer = false;
	let pendingSelection: Event | undefined;
	let asking = false;
	const positionFileAsk = (node: HTMLFormElement, anchor: Range | HTMLElement) => {
		document.body.appendChild(node);
		const reference = {
			getBoundingClientRect: () => anchor.getBoundingClientRect(),
			contextElement: viewerRoot
		};
		const cleanup = autoUpdate(reference, node, () => {
			computePosition(reference, node, {
				strategy: 'fixed',
				placement: anchor instanceof Range ? 'bottom-start' : 'bottom-end',
				middleware: [offset(6), flip({ padding: 8 }), shift({ padding: 8, crossAxis: true })]
			}).then(({ x, y }) => {
				node.style.left = `${x}px`;
				node.style.top = `${y}px`;
			});
		});
		return {
			destroy() {
				cleanup();
				node.remove();
			}
		};
	};
	const submitFileAsk = async () => {
		const request = fileAsk;
		const instruction = fileAskInput.trim();
		if (!request || !instruction || asking || !onAskFile) return;
		asking = true;
		try {
			const file = await prepareFile();
			if (fileAsk !== request) return;
			const quote = [request.location, request.text]
				.filter(Boolean)
				.join('\n')
				.split('\n')
				.map((line) => `> ${line}`)
				.join('\n');
			await onAskFile(
				request.text || request.location ? `${quote}\n\n${instruction}` : instruction,
				file
			);
			if (fileAsk === request) fileAsk = null;
		} catch (error) {
			toast.error(error instanceof Error ? error.message : String(error));
		} finally {
			asking = false;
		}
	};
	let openedFile: FilesystemFile | null = null;
	let pendingFile: FilesystemFile | null = null;
	let viewerLabel = '';
	let loadGeneration = 0;
	export let dirty = false;
	let diskChanged = false;
	let overwriteChoice: ((replace: boolean) => void) | null = null;
	let selectedFileLocation: (MachineTarget & { path: string }) | null = null;
	let dirtyChoice: {
		sending: boolean;
		resolve: (confirmed: boolean) => void;
	} | null = null;
	const protectBuffer = async (sending = false) => {
		if (!dirty && !saving) return true;
		if (saving || dirtyChoice) return false;
		const confirmed = await new Promise<boolean>((resolve) => {
			dirtyChoice = { sending, resolve };
		});
		dirtyChoice = null;
		if (!confirmed) return false;
		if (sending) {
			try {
				await (commentPreviewRef ?? filePreviewRef).save();
			} catch (error) {
				toast.error(String(error));
				return false;
			}
			if (dirty) return false;
		} else {
			await (commentPreviewRef ?? filePreviewRef)?.discard();
			dirty = false;
		}
		return true;
	};
	export const requestClose = () => protectBuffer();
	export const hasUnsavedChanges = () => dirty || saving;
	export const browseDirectory = (path: string) => loadDir(path);
	export const refreshDirectory = () => !selectedFile && refreshBrowser();
	export const revealPage = (page: number | null) => {
		documentTargetPage = normalizeDocumentTargetPage(page);
	};

	const publishFile = () => {
		if (!openedFile) return;
		machineContext = {
			machineId: machineIdOf(openedFile)!,
			currentDirectory: currentPath,
			file: openedFile
		};
	};
	const captureSelection = (event?: Event) => {
		if (!active || usingFileAsk || dirtyChoice || asking) return;
		const grid =
			event instanceof CustomEvent && event.type === 'spreadsheetselection'
				? (event.detail as { text: string; location: string; anchor: Range })
				: null;
		// Focused cells publish their own selection; the browser's text selection is unrelated.
		if (
			!grid &&
			document.activeElement?.matches('[data-cell]') &&
			viewerRoot?.contains(document.activeElement)
		)
			return;
		if (selectingWithPointer) {
			pendingSelection = event;
			return;
		}
		fileAsk = null;
		const selection = window.getSelection();
		if (!onAskFile || !openedFile || (!grid && (!selection?.rangeCount || selection.isCollapsed)))
			return;
		const range = grid?.anchor ?? selection!.getRangeAt(0);
		if (!viewerRoot?.contains(range.startContainer) || !viewerRoot.contains(range.endContainer))
			return;
		if (
			range.startContainer.parentElement?.closest(
				'button, select, .excel-row-num, .excel-col-hdr, .csv-row-num'
			)
		)
			return;
		const source = grid ?? filePreviewRef?.getSelection();
		const text = source?.text ?? selection!.toString();
		if (!text.trim()) return;
		if (new TextEncoder().encode(text).length > 16384) {
			toast.error($i18n.t('Select less text (maximum 16 KiB).'));
			return;
		}
		const page =
			range.startContainer.parentElement?.closest<HTMLElement>('[data-page-number]')?.dataset
				.pageNumber;
		const location = source?.location ?? (page ? `Page ${page}` : viewerLabel);
		fileAskInput = '';
		fileAsk = {
			text,
			location,
			anchor: range.cloneRange()
		};
	};
	const prepareFile = async (): Promise<FilesystemFile> => {
		const target = openedFile;
		if (!target) throw new Error('Wait for the file to load.');
		if (!(await protectBuffer(true))) throw new Error('File request cancelled.');
		if (
			!openedFile ||
			openedFile.path !== target.path ||
			machineIdOf(openedFile) !== effectiveMachineId ||
			openedFile.session_id !== chatId
		)
			throw new Error('The file or machine changed. Open it again before sending.');
		if (diskChanged)
			throw new Error('The file changed on disk. Reload and select the content again.');
		return structuredClone(openedFile);
	};

	$: {
		(selectedFile, effectiveMachineId, chatId);
		fileAsk = null;
	}
	$: viewerLabel = selectedExcelSheet
		? `Sheet ${selectedExcelSheet}`
		: /\.(pdf|docx|pptx)$/i.test(selectedFile ?? '')
			? `Page ${currentSlide + 1}`
			: '';
	// Preserve translations for the former save notifications during extraction.
	// $i18n.t('File saved'); $i18n.t('Failed to save file');
	const saveFile = async (content: string) => {
		const target = selectedFileLocation;
		if (
			diskChanged &&
			!(await new Promise<boolean>((resolve) => {
				overwriteChoice = resolve;
			}))
		)
			throw new Error('Save cancelled.');
		const current = getMachine();
		if (
			!target ||
			!current ||
			current.baseUrl !== target.baseUrl ||
			current.context.modelId !== target.context.modelId ||
			current.context.chatId !== target.context.chatId ||
			!selectedFileWritable
		)
			throw new Error('File is not writable.');
		const name = target.path.split('/').pop()!;
		const dir = target.path.slice(0, target.path.lastIndexOf('/') + 1) || '/';
		const result = await uploadToMachine(
			current,
			dir,
			new File([content], name, { type: 'text/plain' })
		);
		if (!result) throw new Error('Failed to save file. Your changes are still in the editor.');
		if (selectedFileLocation === target) {
			fileContent = content;
			diskChanged = false;
			selectedFileVersion = '';
		}
		await tick();
		onFileSaved?.(content);
	};

	// Sessions panel state
	let terminalExpanded = false;
	let hasSessions = false;
	let terminalHeight = 200; // px, default when expanded
	let isDraggingHandle = false;
	let containerEl: HTMLElement;
	type ComparisonFile = { name: string; path: string; size?: number };
	let pinnedComparison: ComparisonFile | null = null;
	let comparison: {
		files: [ComparisonFile, ComparisonFile];
		machine: MachineTarget;
		chatId: string | null;
		opener: HTMLElement | null;
	} | null = null;
	const comparisonFile = (entry: FileEntry & { fullPath: string }): ComparisonFile => ({
		name: entry.name,
		path: entry.fullPath,
		size: entry.size
	});
	const openComparison = (files: [ComparisonFile, ComparisonFile]) => {
		if (!selectedMachine || files[0].path === files[1].path) return;
		comparison = {
			files: files.map((file) => ({ ...file })) as [ComparisonFile, ComparisonFile],
			machine: { ...selectedMachine },
			chatId,
			opener: document.activeElement instanceof HTMLElement ? document.activeElement : null
		};
	};
	const closeComparison = async () => {
		const opener = comparison?.opener;
		comparison = null;
		await tick();
		// Let the modal's focus trap finish releasing before restoring the browser control.
		setTimeout(() => (opener?.isConnected ? opener : containerEl)?.focus(), 0);
	};

	let resizeY = 0;
	let resizeHeight = 0;

	// Directory state
	let currentPath = savedPath;
	let homeDirectory: string | null = null;
	let fileRoot: MachineFileRoot | null = savedFileRoot;
	let entries: FileEntry[] = [];
	let currentWritable = true;
	let loading = false;
	let error: string | null = null;

	// Browser view state
	type SortMode = 'name' | 'size' | 'date' | 'created';
	type BrowserRow = FileEntry & {
		fullPath: string;
		parentPath: string;
		depth: number;
		rowIndex: number;
	};
	type FileSearchTarget = {
		line: number;
		column: number;
		length: number;
		requestId: number;
	};

	let sortBy: SortMode = 'name';
	let sortAsc = true;
	let showHidden = false;
	let viewMode: 'grid' | 'list' = 'list';
	let visibleEntries: BrowserRow[] = [];
	let expandedDirs: Set<string> = new Set();
	let treeCache: Map<string, FileEntry[]> = new Map();
	let loadingDirs: Set<string> = new Set();
	let directoryMenu: { x: number; y: number } | null = null;
	let searchQuery = '';
	let showSearch = false;
	let searchInput: HTMLInputElement;
	const toggleSearch = async () => {
		if (onSelectDirectory) return;
		showSearch = !showSearch;
		if (!showSearch) searchQuery = '';
		await tick();
		if (showSearch) searchInput?.focus();
		else containerEl?.querySelector<HTMLButtonElement>('[data-file-search-toggle]')?.focus();
	};
	let matchResults: MachineFileMatch[] | null = null;
	let matchLoading = false;
	let matchLoadingMore = false;
	let matchError: string | null = null;
	let matchLoadMoreError = false;
	let nextMatchOffset: number | null = null;
	let matchTimer: ReturnType<typeof setTimeout> | null = null;
	let matchController: AbortController | null = null;
	let matchRequestId = 0;
	let searchTargetRequestId = 0;

	$: searchText = searchQuery.trim();
	$: isSearching = Boolean(searchText);
	$: filenameMatches = matchResults?.filter((match) => match.name_match) ?? [];
	$: contentOnlyMatches = matchResults?.filter((match) => !match.name_match) ?? [];

	/** Normalize Windows backslashes and collapse duplicate separators. */
	const normalizePath = (path: string) => path.replace(/\\/g, '/').replace(/\/{2,}/g, '/');

	const cleanEntryName = (name: string) =>
		normalizePath(name).split('/').filter(Boolean).at(-1) ?? name.replace(/\/+$/, '');

	const normalizeEntries = (items: FileEntry[]) =>
		items
			.filter((entry) => !onSelectDirectory || entry.type === 'directory')
			.map((entry) => ({ ...entry, name: cleanEntryName(entry.name) }));

	const asDirectoryPath = (path: string) => {
		const normalized = normalizePath(path || '/');
		if (normalized === '/') return '/';
		return normalized.endsWith('/') ? normalized : `${normalized}/`;
	};

	const joinPath = (parentPath: string, name: string) => {
		const parent = asDirectoryPath(parentPath);
		const child = cleanEntryName(name);
		if (!child) return parent;
		return normalizePath(`${parent}${child}`);
	};

	const sortEntries = (items: FileEntry[], mode: SortMode, asc: boolean): FileEntry[] => {
		return [...items].sort((a, b) => {
			// Directories always first
			if (a.type !== b.type) return a.type === 'directory' ? -1 : 1;
			if (mode === 'created') {
				// Older servers and some filesystems do not expose creation time.
				if (a.created == null && b.created != null) return 1;
				if (a.created != null && b.created == null) return -1;
				const cmp = (a.created ?? 0) - (b.created ?? 0) || a.name.localeCompare(b.name);
				return asc ? cmp : -cmp;
			}
			if (mode === 'date') {
				if (a.modified !== undefined && b.modified !== undefined) {
					return asc ? a.modified - b.modified : b.modified - a.modified;
				}
				const cmp = a.name.localeCompare(b.name);
				return asc ? cmp : -cmp;
			}
			if (mode === 'size') {
				if (a.size !== undefined && b.size !== undefined) {
					return asc ? a.size - b.size : b.size - a.size;
				}
				const cmp = a.name.localeCompare(b.name);
				return asc ? cmp : -cmp;
			}
			const cmp = a.name.localeCompare(b.name);
			return asc ? cmp : -cmp;
		});
	};

	const toggleSort = (mode: SortMode) => {
		if (sortBy === mode) {
			sortAsc = !sortAsc;
		} else {
			sortBy = mode;
			sortAsc = mode !== 'date' && mode !== 'created';
		}
		localStorage.setItem('fileNav:sortBy', sortBy);
		localStorage.setItem('fileNav:sortAsc', String(sortAsc));
		void refreshBrowser();
	};

	const filterEntries = (items: FileEntry[], hiddenVisible: boolean) =>
		hiddenVisible ? items : items.filter((entry) => !entry.name.startsWith('.'));

	const entryPath = (parentPath: string, entry: FileEntry) =>
		entry.type === 'directory'
			? asDirectoryPath(joinPath(parentPath, entry.name))
			: joinPath(parentPath, entry.name);

	const withRowIndexes = (rows: Omit<BrowserRow, 'rowIndex'>[]): BrowserRow[] =>
		rows.map((row, rowIndex) => ({ ...row, rowIndex }));

	const buildVisibleRows = (
		items: FileEntry[],
		parentPath: string,
		expanded: Set<string>,
		cache: Map<string, FileEntry[]>,
		hiddenVisible: boolean,
		mode: SortMode,
		asc: boolean,
		depth = 0
	): Omit<BrowserRow, 'rowIndex'>[] =>
		sortEntries(filterEntries(items, hiddenVisible), mode, asc).flatMap((entry) => {
			const fullPath = entryPath(parentPath, entry);
			const row = { ...entry, fullPath, parentPath, depth };
			const children =
				entry.type === 'directory' && expanded.has(fullPath)
					? buildVisibleRows(
							cache.get(fullPath) ?? [],
							fullPath,
							expanded,
							cache,
							hiddenVisible,
							mode,
							asc,
							depth + 1
						)
					: [];
			return [row, ...children];
		});

	$: visibleEntries = withRowIndexes(
		buildVisibleRows(
			entries,
			currentPath,
			viewMode === 'list' ? expandedDirs : new Set(),
			treeCache,
			showHidden,
			sortBy,
			sortAsc
		)
	);

	const changeViewMode = (mode: 'grid' | 'list') => {
		clearSelection();
		viewMode = mode;
		localStorage.setItem('fileNav:viewMode', mode);
	};

	// Navigation history
	type NavEntry = { path: string; file: string | null };
	let navHistory: NavEntry[] = [];
	let navIndex = -1;
	let navigatingHistory = false;

	$: canGoBack = navIndex > 0;
	$: canGoForward = navIndex < navHistory.length - 1;

	const pushNavHistory = (path: string, file: string | null = null) => {
		if (navigatingHistory) return;
		// Skip if this is the same as the current entry
		const current = navHistory[navIndex];
		if (current && current.path === path && current.file === file) return;
		// Truncate forward history when navigating to a new location
		if (navIndex < navHistory.length - 1) {
			navHistory = navHistory.slice(0, navIndex + 1);
		}
		navHistory = [...navHistory, { path, file }];
		navIndex = navHistory.length - 1;
	};

	const goBack = async () => {
		if (!canGoBack) return;
		navigatingHistory = true;
		navIndex -= 1;
		const entry = navHistory[navIndex];
		await loadDir(entry.path);
		if (entry.file) {
			const fileName = entry.file.split('/').pop() ?? '';
			await openEntry(
				entries.find((item) => item.name === fileName) ?? {
					name: fileName,
					type: 'file',
					writable: currentWritable
				}
			);
		}
		navigatingHistory = false;
	};

	const goForward = async () => {
		if (!canGoForward) return;
		navigatingHistory = true;
		navIndex += 1;
		const entry = navHistory[navIndex];
		await loadDir(entry.path);
		if (entry.file) {
			const fileName = entry.file.split('/').pop() ?? '';
			await openEntry(
				entries.find((item) => item.name === fileName) ?? {
					name: fileName,
					type: 'file',
					writable: currentWritable
				}
			);
		}
		navigatingHistory = false;
	};

	// File preview state
	let selectedFile: string | null = null;
	let showGitDiff = false;
	let gitFileKey = '';
	$: treeGitStatuses = gitTreeStatus(gitStatus);
	$: if (gitFileKey !== `${effectiveMachineId}:${selectedFile}`) {
		gitFileKey = `${effectiveMachineId}:${selectedFile}`;
		showGitDiff = false;
	}
	$: currentGitFile =
		gitStatus?.is_repo && gitStatus.root && selectedFile
			? (gitStatus.files.find(
					(file) =>
						normalizePath(`${gitStatus!.root}/${file.path}`) === normalizePath(selectedFile!)
				) ?? null)
			: null;
	let selectedFileWritable = true;
	let fileContent: string | null = null;
	let fileImageUrl: string | null = null;
	let fileVideoUrl: string | null = null;
	let fileAudioUrl: string | null = null;
	let filePdfData: ArrayBuffer | null = null;
	let fileSqliteData: ArrayBuffer | null = null;
	let fileModelData: ArrayBuffer | null = null;
	let fileDocxData: ArrayBuffer | null = null;
	let fileLoading = false;
	let filePreviewRef: FilePreview;
	let commentPreviewRef: CommentFilePreview;
	let commentGeneration = 0;
	let gitBaseContent: string | null = null;
	let gitBaseGeneration = 0;
	let gitBaseKey = '';
	const loadGitBase = async (
		target: MachineTarget | null,
		session: string | null,
		status: GitStatus | null,
		file: GitFile | null,
		path: string | null,
		content: string | null,
		loading: boolean,
		_version: number
	) => {
		const generation = ++gitBaseGeneration;
		const key = JSON.stringify([target, session, path]);
		if (key !== gitBaseKey) gitBaseContent = null;
		gitBaseKey = key;
		const root = status?.is_repo && status.root ? normalizePath(status.root) : null;
		if (
			!target ||
			root === null ||
			!path ||
			content === null ||
			loading ||
			file?.binary ||
			!normalizePath(path).startsWith(`${root.replace(/\/$/, '')}/`)
		) {
			gitBaseContent = null;
			return;
		}
		try {
			let base = content;
			if (file?.status === 'untracked' || file?.status === 'added') base = '';
			else if (file) {
				const [unstaged, staged] = await Promise.all([
					file.unstaged
						? gitRequest<{ diff: string }>(target, root, 'diff', {
								file: file.path,
								staged: 'false'
							})
						: null,
					file.staged
						? gitRequest<{ diff: string }>(target, root, 'diff', {
								file: file.path,
								staged: 'true'
							})
						: null
				]);
				if (unstaged) base = reverseGitDiff(base, unstaged.diff);
				if (staged) base = reverseGitDiff(base, staged.diff);
			}
			if (generation === gitBaseGeneration) gitBaseContent = base;
		} catch {
			// A stale patch or unavailable Git service must not interfere with editing.
			if (generation === gitBaseGeneration) gitBaseContent = null;
		}
	};
	$: void loadGitBase(
		gitTarget,
		chatId,
		gitStatus,
		currentGitFile,
		selectedFile,
		fileContent,
		fileLoading,
		commentGeneration
	);
	let fileSearchTarget: FileSearchTarget | null = null;
	let documentTargetPage: number | null = null;

	// Office preview state
	let fileOfficeSlides: string[] | null = null;
	let currentSlide = 0;
	let selectedExcelSheet = '';

	// File preview toolbar state (bound from FilePreview)
	let showRaw = false;
	let saving = false;

	const MD_EXTS = new Set(['md', 'markdown', 'mdx']);
	const CSV_EXTS = new Set(['csv', 'tsv']);
	const HTML_EXTS = new Set(['html', 'htm']);
	const OFFICE_EXTS = new Set(['docx', 'xlsx', 'xls', 'pptx']);
	const EXTRACTED_EXTS = new Set(['doc', 'ppt', 'rtf', 'odt', 'ods', 'odp', 'epub', 'eml', 'msg']);
	const getFileExt = (path: string | null) => path?.split('.').pop()?.toLowerCase() ?? '';

	$: isMarkdown = MD_EXTS.has(getFileExt(selectedFile));
	$: isCsv = CSV_EXTS.has(getFileExt(selectedFile));
	$: isHtml = HTML_EXTS.has(getFileExt(selectedFile));
	$: isJson = ['json', 'jsonc', 'jsonl', 'json5'].includes(getFileExt(selectedFile));
	$: isSvg = getFileExt(selectedFile) === 'svg';
	$: isNotebook = getFileExt(selectedFile) === 'ipynb';
	$: isOfficeFile = OFFICE_EXTS.has(getFileExt(selectedFile));
	$: isTextFile =
		fileContent !== null && fileImageUrl === null && filePdfData === null && !isOfficeFile;

	// Upload / folder creation
	let isDragOver = false;
	let uploading = false;
	let creatingFolder = false;
	let newFolderName = '';
	let newFolderInput: HTMLInputElement;
	let creatingFile = false;
	let newFileName = '';
	let newFileInput: HTMLInputElement;
	let directoryUploadInput: HTMLInputElement;

	// Delete confirmation
	let deleteTarget: { path: string; name: string } | null = null;
	let showDeleteConfirm = false;
	let shiftKey = false;

	// Machine resolution
	let selectedMachine: MachineTarget | null = null;
	let machineChatContextPending = false;
	let machineChatContextHidden = false;
	let isPerChatMachine = false;

	const getMachine = (): MachineTarget | null => {
		const systemMachine = effectiveMachineId
			? (($machines ?? []).find((t) => t.id === effectiveMachineId) ?? null)
			: ($machines?.[0] ?? null);
		isPerChatMachine = !!systemMachine && systemMachine?.scope === 'chat';
		machineChatContextHidden = isPerChatMachine && isTemporaryChatId(chatId);
		machineChatContextPending =
			isPerChatMachine && !machineChatContextHidden && !isSavedChatId(chatId);
		if (machineChatContextHidden || machineChatContextPending) return null;

		if (target !== undefined) return target;
		return resolveMachineTarget(
			effectiveMachineId ?? systemMachine?.id ?? null,
			$machines ?? [],
			getAccessToken(),
			{ chatId: chatId, modelId: modelId }
		);
	};

	// Detect machine or chat changes — the explicit store references ensure
	// Svelte re-runs this block when any of them update.
	// The `mounted` flag prevents the initial run from racing with onMount.
	let prevMachineUrl = '';
	let prevModelId: string | null | undefined;
	let prevMachineId = effectiveMachineId;
	let prevChatId = chatId;
	let prevFolderDirectory: string | null = null;
	let mounted = false;
	let disposed = false;
	$: {
		(effectiveMachineId, target, modelId, $machines, $settings);
		const machine = getMachine();
		selectedMachine = machine;

		const chatChanged = chatId !== prevChatId;
		const oldChatId = prevChatId;
		if (chatChanged) prevChatId = chatId;
		const folderChanged = folderDirectory !== prevFolderDirectory;
		prevFolderDirectory = folderDirectory;

		const machineChanged =
			machine &&
			(machine.baseUrl !== prevMachineUrl ||
				machine.context.modelId !== prevModelId ||
				effectiveMachineId !== prevMachineId);
		if (machineChanged) {
			prevMachineUrl = machine.baseUrl;
			prevModelId = machine.context.modelId;
			prevMachineId = effectiveMachineId;
		}

		if (chatChanged || machineChanged || !machine) {
			comparison = null;
			pinnedComparison = null;
		}

		if (mounted && machine) {
			if (chatChanged && chatId && !oldChatId && !machineChanged) {
				if (selectedFileLocation)
					selectedFileLocation = { ...machine, path: selectedFileLocation.path };
				if (openedFile) {
					openedFile = { ...openedFile, session_id: chatId };
					publishFile();
				}
				// Keep the draft's browsed path; chat submission initializes the session cwd.
			} else if (machineChanged || chatChanged || folderChanged) {
				const generation = ++loadGeneration;
				savedPathLoaded = false;
				openedFile = null;
				if (machineContext) machineContext = { ...machineContext, file: null };
				// Machine switched, new chat started, or switched between
				// existing chats — re-fetch the session cwd.
				loading = true;
				error = null;
				entries = [];
				resetTreeState();
				(async () => {
					const cwd = await getCwd(machine);
					if (disposed || generation !== loadGeneration) return;
					const serverPath = applyCwd(cwd);
					savedPath = folderDirectory || serverPath;
					loadDir(savedPath);
				})();
			}
		}
	}

	// Helpers
	const IMAGE_EXTS = new Set(['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'ico', 'avif']);
	const VIDEO_EXTS = new Set(['mp4', 'webm', 'mov', 'ogv', 'avi', 'mkv']);
	const AUDIO_EXTS = new Set(['mp3', 'wav', 'ogg', 'oga', 'flac', 'm4a', 'aac', 'wma', 'opus']);
	const SQLITE_EXTS = new Set(['db', 'sqlite', 'sqlite3', 'db3']);
	const isImage = (path: string) => IMAGE_EXTS.has(path.split('.').pop()?.toLowerCase() ?? '');
	const isVideo = (path: string) => VIDEO_EXTS.has(path.split('.').pop()?.toLowerCase() ?? '');
	const isAudio = (path: string) => AUDIO_EXTS.has(path.split('.').pop()?.toLowerCase() ?? '');
	const isSqlite = (path: string) => SQLITE_EXTS.has(path.split('.').pop()?.toLowerCase() ?? '');
	const isPdf = (path: string) => path.split('.').pop()?.toLowerCase() === 'pdf';
	const isOffice = (path: string) => OFFICE_EXTS.has(path.split('.').pop()?.toLowerCase() ?? '');

	const resetTreeState = () => {
		expandedDirs = new Set();
		treeCache = new Map();
		loadingDirs = new Set();
	};

	const saveTreeState = () => {
		treeExpandedCache.set(currentPath, [...expandedDirs]);
		treeContentsCache.set(currentPath, [...treeCache.entries()]);
	};

	const restoreTreeState = (path: string) => {
		expandedDirs = new Set(treeExpandedCache.get(path) ?? []);
		treeCache = new Map(treeContentsCache.get(path) ?? []);
		loadingDirs = new Set();
	};

	const invalidateTreeCache = (...paths: string[]) => {
		const directories = paths.map(asDirectoryPath);
		const next = new Map(treeCache);
		for (const key of next.keys()) {
			if (directories.some((directory) => key === directory || key.startsWith(directory))) {
				next.delete(key);
			}
		}
		treeCache = next;
	};

	const toggleHidden = () => {
		showHidden = !showHidden;
		localStorage.setItem('fileNav:showHidden', String(showHidden));
		clearSelection();
		void refreshBrowser();
	};

	const closeDirectoryMenu = () => {
		directoryMenu = null;
	};

	const positionDirectoryMenu = (node: HTMLElement, point: { x: number; y: number }) => {
		const update = (point: { x: number; y: number }) => {
			computePosition({ getBoundingClientRect: () => new DOMRect(point.x, point.y) }, node, {
				strategy: 'fixed',
				placement: 'bottom-start',
				middleware: [flip(), shift({ padding: 8 })]
			}).then(({ x, y }) => {
				node.style.left = `${x}px`;
				node.style.top = `${y}px`;
			});
		};
		update(point);
		return { update };
	};

	const parentDirectoryPath = (path: string) => {
		const normalized = normalizePath(path);
		const slash = normalized.lastIndexOf('/');
		return slash > 0 ? asDirectoryPath(normalized.slice(0, slash)) : '/';
	};

	const relativeParentPath = (path: string) => {
		const slash = path.lastIndexOf('/');
		return slash === -1 ? '' : path.slice(0, slash);
	};

	const clearMatchRequest = () => {
		if (matchTimer) {
			clearTimeout(matchTimer);
			matchTimer = null;
		}
		matchController?.abort();
		matchController = null;
	};

	const resetMatches = () => {
		matchResults = null;
		matchLoading = false;
		matchLoadingMore = false;
		matchError = null;
		matchLoadMoreError = false;
		nextMatchOffset = null;
	};

	const queueFileSearch = (
		query: string,
		machine: MachineTarget | null,
		path: string,
		hiddenVisible: boolean,
		activeFile: string | null
	) => {
		clearMatchRequest();
		matchRequestId += 1;
		const requestId = matchRequestId;
		if (!query || !machine || activeFile) {
			resetMatches();
			return;
		}

		clearSelection();
		closeDirectoryMenu();
		creatingFolder = false;
		creatingFile = false;
		matchLoading = true;
		matchLoadingMore = false;
		matchError = null;
		matchLoadMoreError = false;
		nextMatchOffset = null;
		matchResults = null;
		const controller = new AbortController();
		matchController = controller;
		matchTimer = setTimeout(async () => {
			const data = await getFileMatches(machine, query, path, hiddenVisible, 0, controller.signal);
			if (requestId !== matchRequestId) return;
			if (data) {
				matchResults = data.results;
				nextMatchOffset = data.next_offset;
			} else if (!controller.signal.aborted) {
				matchError = $i18n.t('Failed to search files');
				matchResults = [];
			}
			matchLoading = false;
		}, 200);
	};

	$: queueFileSearch(searchText, selectedMachine, currentPath, showHidden, selectedFile);

	const loadMoreMatches = async () => {
		const offset = nextMatchOffset;
		if (offset === null || !isSearching || matchLoading || matchLoadingMore || matchLoadMoreError) {
			return;
		}
		const machine = selectedMachine;
		if (!machine) return;

		const requestId = matchRequestId;
		matchLoadingMore = true;
		const controller = new AbortController();
		matchController = controller;
		const data = await getFileMatches(
			machine,
			searchText,
			currentPath,
			showHidden,
			offset,
			controller.signal
		);
		if (requestId === matchRequestId) {
			if (data) {
				matchResults = [...(matchResults ?? []), ...data.results];
				nextMatchOffset = data.next_offset;
			} else if (!controller.signal.aborted) {
				matchLoadMoreError = true;
			}
			matchLoadingMore = false;
		}
	};

	const loadMoreOnVisible = (node: HTMLElement) => {
		const observer = new IntersectionObserver(
			([entry]) => {
				if (entry.isIntersecting) void loadMoreMatches();
			},
			{ rootMargin: '160px' }
		);
		observer.observe(node);
		return { destroy: () => observer.disconnect() };
	};

	const labelFromPath = (path: string) => {
		const parts = normalizePath(path).split('/').filter(Boolean);
		return parts.at(-1) ?? '/';
	};

	const setFileRoot = (root?: MachineFileRoot) => {
		const previousRoot = fileRoot?.path ?? null;
		fileRoot = root?.path
			? {
					path: asDirectoryPath(root.path),
					label: root.label || labelFromPath(root.path)
				}
			: null;
		savedFileRoot = fileRoot;
		if ((fileRoot?.path ?? null) !== previousRoot) resetTreeState();
	};

	const isInsideFileRoot = (path: string) => {
		if (!fileRoot) return true;
		const directory = asDirectoryPath(path);
		return directory === fileRoot.path || directory.startsWith(fileRoot.path);
	};

	const clampToFileRoot = (path: string) => {
		if (!fileRoot) return asDirectoryPath(path);
		return isInsideFileRoot(path) ? asDirectoryPath(path) : fileRoot.path;
	};

	const rootFromCwd = (cwd: MachineCwd | null) => {
		const rootPath = cwd?.root?.path ? asDirectoryPath(cwd.root.path) : null;
		return rootPath && rootPath !== '/' ? cwd?.root : undefined;
	};

	const applyCwd = (cwd: MachineCwd | null) => {
		homeDirectory = cwd?.home ? asDirectoryPath(cwd.home) : null;
		const cwdPath = cwd?.cwd ? asDirectoryPath(cwd.cwd) : null;
		setFileRoot(rootFromCwd(cwd));
		const path = cwdPath ?? fileRoot?.path ?? '/';
		return clampToFileRoot(path);
	};

	$: rootLabel = fileRoot?.path === homeDirectory ? $i18n.t('Home') : (fileRoot?.label ?? '');

	const buildBreadcrumbs = (path: string, rootLabel: string) => {
		if (fileRoot) {
			const directory = clampToFileRoot(path);
			const relative = directory === fileRoot.path ? '' : directory.slice(fileRoot.path.length);
			const parts = relative.split('/').filter(Boolean);
			return parts.reduce(
				(acc, part) => {
					const prev = acc[acc.length - 1];
					acc.push({ label: part, path: asDirectoryPath(joinPath(prev.path, part)) });
					return acc;
				},
				[{ label: rootLabel, path: fileRoot.path }]
			);
		}

		const parts = path.split('/').filter(Boolean);
		const isDrive = /^[A-Za-z]:$/.test(parts[0] ?? '');
		const root = isDrive ? { label: parts[0], path: `${parts[0]}/` } : { label: '/', path: '/' };
		return (isDrive ? parts.slice(1) : parts).reduce(
			(acc, part) => {
				const prev = acc[acc.length - 1];
				acc.push({ label: part, path: asDirectoryPath(joinPath(prev.path, part)) });
				return acc;
			},
			[root]
		);
	};

	// File preview management
	const clearFilePreview = () => {
		commentGeneration++;
		fileSearchTarget = null;
		documentTargetPage = null;
		fileContent = null;
		if (fileImageUrl) {
			URL.revokeObjectURL(fileImageUrl);
			fileImageUrl = null;
		}
		if (fileVideoUrl) {
			URL.revokeObjectURL(fileVideoUrl);
			fileVideoUrl = null;
		}
		if (fileAudioUrl) {
			URL.revokeObjectURL(fileAudioUrl);
			fileAudioUrl = null;
		}
		filePdfData = null;
		fileSqliteData = null;
		fileModelData = null;
		fileDocxData = null;
		fileOfficeSlides = null;
		currentSlide = 0;
		selectedExcelSheet = '';
	};

	// Directory operations
	const loadDir = async (
		path: string,
		options: { preserveTree?: boolean; restoreTree?: boolean } = {}
	) => {
		if (disposed) return;
		if (!(await protectBuffer())) return;
		const generation = ++loadGeneration;
		const selector = effectiveMachineId,
			session = chatId;
		const machine = selectedMachine;
		if (!machine) return;
		const directory = clampToFileRoot(path);
		if (options.restoreTree) {
			restoreTreeState(directory);
		} else if (!options.preserveTree && directory !== currentPath) {
			resetTreeState();
		}

		openedFile = null;
		selectedFileLocation = null;
		dirty = false;
		loading = true;
		error = null;
		selectedFile = null;
		selectedFileWritable = true;
		clearFilePreview();
		clearSelection();
		if (!options.preserveTree || directory !== currentPath || !machineContext) {
			machineContext = { machineId: effectiveMachineId, currentDirectory: directory };
		}
		currentPath = directory;
		onViewChange?.(captureView());
		savedPath = directory;
		savedPathLoaded = true;
		pushNavHistory(directory);

		const result = await listFiles(machine, directory);
		if (generation !== loadGeneration || selector !== effectiveMachineId || session !== chatId)
			return;
		loading = false;

		if (result === null) {
			error = 'Failed to load directory. Check the machine in Settings → Integrations.';
			entries = [];
		} else {
			currentWritable = result.writable !== false;
			entries = normalizeEntries(result.entries);
			treeCache = new Map(treeCache).set(directory, entries);
			saveTreeState();
		}
		return result !== null;
	};

	const fetchExpandedDir = async (path: string) => {
		const machine = selectedMachine;
		if (!machine) return null;
		const directory = asDirectoryPath(path);
		loadingDirs = new Set(loadingDirs).add(directory);
		const result = await listFiles(machine, directory);
		const nextLoading = new Set(loadingDirs);
		nextLoading.delete(directory);
		loadingDirs = nextLoading;
		if (result === null) return null;
		const normalizedEntries = normalizeEntries(result.entries);
		treeCache = new Map(treeCache).set(directory, normalizedEntries);
		saveTreeState();
		return normalizedEntries;
	};

	// Re-lists the shown folders in place: no spinner, and selection and preview stay put.
	let refreshes = 0;
	const refreshBrowser = async () => {
		const machine = selectedMachine;
		if (!machine || loading) return;
		const refresh = ++refreshes;
		const generation = loadGeneration;
		const paths = [currentPath, ...expandedDirs];
		const listings = await Promise.all(paths.map((path) => listFiles(machine, path)));
		if (refresh !== refreshes || generation !== loadGeneration || loading) return;
		if (listings[0]) {
			error = null;
			currentWritable = listings[0].writable !== false;
			entries = normalizeEntries(listings[0].entries);
		} else {
			error = 'Failed to load directory. Check the machine in Settings → Integrations.';
			entries = [];
			clearSelection();
		}
		const cache = new Map(treeCache);
		paths.forEach(
			(path, i) => listings[i] && cache.set(path, normalizeEntries(listings[i].entries))
		);
		treeCache = cache;
		saveTreeState();
	};

	// Watcher events name no files, so the open file reloads when its listing changes.
	// Empty means "take the next listing as is" (unknown, or our own save).
	let selectedFileVersion = '';
	const entryVersion = (entry?: FileEntry) =>
		entry?.modified === undefined ? '' : `${entry.modified}:${entry.size}`;
	const refreshSelectedFile = async () => {
		await refreshBrowser();
		if (!selectedFile || saving) return;
		const fileName = selectedFile.split('/').pop();
		const entry = entries.find((item) => item.name === fileName);
		const version = entryVersion(entry);
		if (!entry || version === selectedFileVersion) return;
		const previous = selectedFileVersion;
		selectedFileVersion = version;
		if (previous) await openEntry(entry, { refresh: true });
	};

	// The machine's watcher reports real changes, including ones made outside the chat.
	let watchedFolder = '';
	let stopWatching: (() => void) | undefined;
	let watcherConnected = false;
	const watchFolder = async (machine: MachineTarget | null, directory: string, on: boolean) => {
		const folder = on && machine ? `${machine.baseUrl}:${directory}` : '';
		if (folder === watchedFolder) return;
		watchedFolder = folder;
		stopWatching?.();
		stopWatching = undefined;
		watcherConnected = false;
		if (!machine || !folder || !(await getMachineFeatures(machine)).events) return;
		if (folder !== watchedFolder || disposed) return;
		stopWatching = watchMachineFiles(
			machine,
			directory,
			() => (selectedFile ? refreshSelectedFile() : refreshBrowser()),
			(message) => (watcherConnected = !message)
		);
	};
	$: void watchFolder(
		selectedMachine,
		currentPath,
		mounted && active && savedPathLoaded && !onSelectDirectory
	);

	const toggleExpand = async (path: string) => {
		const directory = asDirectoryPath(path);
		if (expandedDirs.has(directory)) {
			const next = new Set(expandedDirs);
			next.delete(directory);
			expandedDirs = next;
			saveTreeState();
			return;
		}

		expandedDirs = new Set(expandedDirs).add(directory);
		machineContext = { machineId: effectiveMachineId, currentDirectory: directory };
		saveTreeState();

		const result = await fetchExpandedDir(directory);
		if (result === null) {
			const next = new Set(expandedDirs);
			next.delete(directory);
			expandedDirs = next;
			saveTreeState();
			toast.error($i18n.t('Failed to load folder'));
		} else {
			treeCache = new Map(treeCache);
		}
	};

	const openEntry = async (
		entry: FileEntry,
		options: { page?: unknown; refresh?: boolean } = {}
	) => {
		if (disposed) return;
		const fullPath =
			'fullPath' in entry ? (entry as BrowserRow).fullPath : entryPath(currentPath, entry);
		const parentPath = 'parentPath' in entry ? (entry as BrowserRow).parentPath : currentPath;
		if (entry.type === 'directory') {
			await loadDir(fullPath);
			return;
		}

		if (onOpenFile && !options.refresh && fullPath !== initialFile?.path) {
			onOpenFile(fullPath, normalizeDocumentTargetPage(options.page));
			return;
		}

		if (options.refresh && (dirty || saving)) {
			diskChanged = true;
			return;
		}
		if (!(await protectBuffer())) return;
		const filePath = fullPath;
		if (parentPath !== currentPath) {
			await loadDir(parentPath);
		}
		const listedEntry = entries.find((item) => item.name === entry.name) ?? entry;
		selectedFileVersion = entryVersion(listedEntry);
		selectedFileWritable =
			(listedEntry.writable ?? currentWritable) &&
			!EXTRACTED_EXTS.has(
				filePath
					.split('/')
					.pop()
					?.match(/.+\.([^.]+)$/)?.[1]
					.toLowerCase() ?? ''
			);
		pushNavHistory(parentPath, filePath);

		const machine = selectedMachine;
		if (!machine) return;

		const generation = ++loadGeneration;
		const selector = effectiveMachineId!,
			session = chatId;
		const previousView =
			openedFile?.path === filePath
				? {
						showRaw,
						currentSlide,
						selectedExcelSheet,
						scroll: viewerRoot?.scrollTop ?? 0
					}
				: null;
		const current = () =>
			generation === loadGeneration && selector === effectiveMachineId && session === chatId;
		openedFile = null;
		if (machineContext) machineContext = { ...machineContext, file: null };
		dirty = false;
		diskChanged = false;
		selectedFileLocation = { ...machine, path: filePath };
		pendingFile = filesystemFile(
			{ path: filePath, name: entry.name, size: entry.size, modified: entry.modified },
			selector,
			session
		);
		selectedFile = filePath;
		fileLoading = true;
		clearFilePreview();
		documentTargetPage = normalizeDocumentTargetPage(
			options.page ?? (previousView ? previousView.currentSlide + 1 : null)
		);
		if (supportsComments(filePath)) {
			if (previousView) {
				currentSlide = previousView.currentSlide;
				selectedExcelSheet = previousView.selectedExcelSheet;
			}
			fileLoading = false;
			return;
		}

		const next = {
			fileImageUrl: null,
			fileVideoUrl: null,
			fileAudioUrl: null,
			filePdfData: null,
			fileSqliteData: null,
			fileModelData: null,
			fileDocxData: null,
			fileOfficeSlides: null,
			currentSlide: 0,
			fileContent: null
		} as any;
		let binary = false;
		if (isImage(filePath)) {
			const result = await downloadFileBlob(machine, filePath);
			if (result) next.fileImageUrl = URL.createObjectURL(await toPreviewBlob(result.blob));
		} else if (isVideo(filePath)) {
			const result = await downloadFileBlob(machine, filePath);
			if (result) next.fileVideoUrl = URL.createObjectURL(await toPreviewBlob(result.blob));
		} else if (isAudio(filePath)) {
			const result = await downloadFileBlob(machine, filePath);
			if (result) next.fileAudioUrl = URL.createObjectURL(await toPreviewBlob(result.blob));
		} else if (isPdf(filePath)) {
			const result = await downloadFileBlob(machine, filePath);
			if (result) next.filePdfData = await result.blob.arrayBuffer();
		} else if (
			isSqlite(filePath) ||
			['glb', 'gltf', 'stl', 'obj', 'ply'].includes(getFileExt(filePath))
		) {
			const result = await downloadFileBlob(machine, filePath);
			if (result) {
				const data = await result.blob.arrayBuffer();
				if (['glb', 'gltf', 'stl', 'obj', 'ply'].includes(getFileExt(filePath)))
					next.fileModelData = data;
				else next.fileSqliteData = data;
			}
		} else if (isOffice(filePath)) {
			const ext = getFileExt(filePath);
			try {
				if (ext === 'docx') {
					const preview = await downloadFilePreview(machine, filePath);
					if (preview) {
						next.filePdfData = await preview.blob.arrayBuffer();
					} else {
						const result = await downloadFileBlob(machine, filePath);
						if (!result) throw new Error('Preview failed');
						const arrayBuffer = await result.blob.arrayBuffer();
						next.fileDocxData = arrayBuffer;
					}
				} else if (ext === 'pptx') {
					const preview = await downloadFilePreview(machine, filePath);
					if (preview) {
						next.filePdfData = await preview.blob.arrayBuffer();
					} else {
						const result = await downloadFileBlob(machine, filePath);
						if (!result) throw new Error('Preview failed');
						const arrayBuffer = await result.blob.arrayBuffer();
						const { pptxToImages } = await import('$lib/utils/pptxToHtml');
						const fallback = await pptxToImages(arrayBuffer);
						next.fileOfficeSlides = fallback.images;
						next.currentSlide = 0;
					}
				}
			} catch (e) {
				console.error('Failed to render Office file:', e);
				next.fileContent = $i18n.t('Error previewing file: {{error}}', {
					error: e instanceof Error ? e.message : $i18n.t('Unknown error')
				});
			}
		} else {
			const result = await readFile(machine, filePath);
			next.fileContent = result?.content ?? null;
			binary = result?.binary ?? false;
		}
		if (!current()) {
			[next.fileImageUrl, next.fileVideoUrl, next.fileAudioUrl]
				.filter(Boolean)
				.forEach((url) => URL.revokeObjectURL(url));
			return;
		}
		fileImageUrl = next.fileImageUrl;
		fileVideoUrl = next.fileVideoUrl;
		fileAudioUrl = next.fileAudioUrl;
		filePdfData = next.filePdfData;
		fileSqliteData = next.fileSqliteData;
		fileModelData = next.fileModelData;
		fileDocxData = next.fileDocxData;
		fileOfficeSlides = next.fileOfficeSlides;
		currentSlide = next.currentSlide;
		fileContent = next.fileContent;
		if (binary) selectedFileWritable = false;
		fileLoading = false;
		if (
			next.fileContent !== null ||
			[
				next.fileImageUrl,
				next.fileVideoUrl,
				next.fileAudioUrl,
				next.filePdfData,
				next.fileSqliteData,
				next.fileModelData,
				next.fileDocxData,
				next.fileOfficeSlides
			].some(Boolean)
		) {
			openedFile = pendingFile;

			publishFile();
		}
		if (previousView) {
			showRaw = previousView.showRaw;
			currentSlide = previousView.currentSlide;
			await tick();
			if (viewerRoot) viewerRoot.scrollTop = previousView.scroll;
		}
	};

	const openFileMatch = async (match: MachineFileMatch) => {
		if (match.type === 'directory') {
			searchQuery = '';
			await loadDir(match.path);
			return;
		}
		await openEntry({
			name: match.name,
			type: 'file',
			size: 0,
			fullPath: match.path,
			parentPath: parentDirectoryPath(match.path),
			depth: 0,
			rowIndex: -1
		} as BrowserRow);
	};

	// The path bar cannot tell a file from a folder
	const goToPath = async (path: string) => {
		const machine = selectedMachine;
		const generation = loadGeneration;
		const selector = effectiveMachineId,
			session = chatId;
		const filePath = path.replace(/\/$/, '');
		const fileName = filePath.split('/').pop();
		const parentPath = parentDirectoryPath(filePath);
		const listing =
			machine && !onSelectDirectory && isInsideFileRoot(parentPath)
				? await listFiles(machine, parentPath)
				: null;
		if (generation !== loadGeneration || selector !== effectiveMachineId || session !== chatId)
			return;
		const entry = listing?.entries.find(
			(item) => item.type === 'file' && cleanEntryName(item.name) === fileName
		);
		if (entry) {
			await openEntry({
				...entry,
				name: fileName,
				fullPath: filePath,
				parentPath,
				depth: 0,
				rowIndex: -1
			} as BrowserRow);
		} else if (initialFile && onBrowseDirectory) {
			onBrowseDirectory(path);
		} else {
			await loadDir(path);
		}
	};

	const openContentMatch = async (match: MachineFileMatch, contentMatch: MachineContentMatch) => {
		await openFileMatch(match);
		fileSearchTarget = {
			line: contentMatch.line,
			column: contentMatch.column,
			length: searchText.length,
			requestId: ++searchTargetRequestId
		};
	};

	let downloading = false;

	const downloadFile = async (path: string) => {
		const machine = selectedMachine;
		if (!machine || downloading) return;

		downloading = true;
		const toastId = toast.loading($i18n.t('Preparing download...'), { duration: Infinity });
		try {
			// Directories end with '/', downloaded as a ZIP archive
			const isDir = path.endsWith('/');
			const result = isDir
				? await archiveFromMachine(machine, [path.replace(/\/$/, '')])
				: await downloadFileBlob(machine, path);
			if (!result) {
				toast.error($i18n.t('Download failed'));
				return;
			}
			const url = URL.createObjectURL(result.blob);
			const a = document.createElement('a');
			a.href = url;
			a.download = result.filename;
			a.click();
			URL.revokeObjectURL(url);
		} finally {
			toast.dismiss(toastId);
			downloading = false;
		}
	};

	$: dragContext = JSON.stringify([
		selectedMachine?.baseUrl,
		selectedMachine?.context.modelId,
		chatId ?? null
	]);

	// Drag-and-drop upload
	type UploadEntry = DroppedEntry;

	const handleDragOver = (e: DragEvent) => {
		if (selectedFile) return;
		if (!currentWritable) return;
		const types = e.dataTransfer?.types;
		if (!types?.includes('Files') && !types?.includes('application/x-machine-file-move')) return;
		e.preventDefault();
		e.stopPropagation();
		isDragOver = types.includes('Files');
	};

	const handleDrop = async (e: DragEvent) => {
		e.preventDefault();
		e.stopPropagation();
		isDragOver = false;

		const machine = selectedMachine;
		if (selectedFile || !machine || !currentWritable) return;

		const rawMove = e.dataTransfer?.getData('application/x-machine-file-move');
		if (rawMove) {
			try {
				const data = JSON.parse(rawMove);
				if (data.context !== dragContext) return;
				const paths = (data.paths || (data.path ? [data.path] : [])) as string[];
				await handleMovePaths(paths, currentPath);
			} catch {}
			return;
		}

		if (e.dataTransfer && !uploading) await handleUploadEntries(readDroppedFiles(e.dataTransfer));
	};

	const handleUploadEntries = async (input: UploadEntry[] | Promise<UploadEntry[]>) => {
		const machine = selectedMachine;
		if (!machine || !currentWritable || uploading) return;
		const destination = currentPath;
		const sessionId = chatId ?? undefined;
		uploading = true;
		announce($i18n.t('Uploading...'));
		try {
			for (const entry of await input) {
				if (
					entry.path
						.split('/')
						.some((part) => !part || part === '.' || part === '..' || /[\\\0]/.test(part))
				) {
					throw new Error(`Invalid upload path: ${entry.path}`);
				}
				const path = `${destination.replace(/\/$/, '')}/${entry.path}`;
				const result = entry.file
					? await uploadToMachine(machine, path.slice(0, path.lastIndexOf('/')) || '/', entry.file)
					: await createDirectory(machine, path);
				if (!result) throw new Error(entry.path);
			}
			announce($i18n.t('File uploaded successfully'));
		} catch (error) {
			toast.error(`${$i18n.t('Upload failed')}: ${error instanceof Error ? error.message : error}`);
		} finally {
			uploading = false;
			if (selectedMachine?.baseUrl === machine.baseUrl && (chatId ?? undefined) === sessionId) {
				invalidateTreeCache(destination);
				if (currentPath === destination && !selectedFile) await refreshBrowser();
			}
		}
	};

	const handleUploadFiles = (files: File[]) =>
		handleUploadEntries(
			files.map((file) => ({ path: file.webkitRelativePath || file.name, file }))
		);

	const openUploadPicker = (folder = false) => {
		directoryUploadInput.webkitdirectory = folder;
		directoryUploadInput.click();
	};

	// Folder creation
	const startNewFolderIn = async (path: string) => {
		if (await loadDir(path)) await startNewFolder();
	};

	const startNewFolder = async () => {
		if (!currentWritable) return;
		creatingFolder = true;
		newFolderName = '';
		await tick();
		newFolderInput?.focus();
	};

	const submitNewFolder = async () => {
		const name = newFolderName.trim();
		creatingFolder = false;
		newFolderName = '';
		if (!name) return;

		const machine = selectedMachine;
		if (!machine) return;

		const result = await createDirectory(machine, `${currentPath}${name}`);
		toast[result ? 'success' : 'error'](
			result ? $i18n.t('Folder created') : $i18n.t('Failed to create folder')
		);
		invalidateTreeCache(currentPath);
		await refreshBrowser();
	};

	// File creation
	const startNewFileIn = async (path: string) => {
		if (await loadDir(path)) await startNewFile();
	};

	const startNewFile = async () => {
		if (!currentWritable) return;
		creatingFile = true;
		newFileName = '';
		await tick();
		newFileInput?.focus();
	};

	const submitNewFile = async () => {
		const name = newFileName.trim();
		creatingFile = false;
		newFileName = '';
		if (!name) return;

		const machine = selectedMachine;
		if (!machine || !currentWritable) return;

		const emptyFile = new File([''], name, { type: 'application/octet-stream' });
		const result = await uploadToMachine(machine, currentPath, emptyFile);
		toast[result ? 'success' : 'error'](
			result ? $i18n.t('File created') : $i18n.t('Failed to create file')
		);
		invalidateTreeCache(currentPath);
		await refreshBrowser();
	};

	// Delete
	const handleDelete = async (path: string, name: string) => {
		const machine = selectedMachine;
		if (!machine || !currentWritable) return;

		const result = await deleteEntry(machine, path);
		toast[result ? 'success' : 'error'](
			result
				? $i18n.t('{{name}} deleted', { name })
				: $i18n.t('Failed to delete {{name}}', { name })
		);
		invalidateTreeCache(currentPath, path);
		await refreshBrowser();
	};

	const requestDelete = (path: string, name: string) => {
		if (!currentWritable) return;
		deleteTarget = { path, name };
		showDeleteConfirm = true;
	};

	// Move (drag-and-drop)
	const sourceParentPath = (source: string) => {
		const cleanSource = normalizePath(source).replace(/\/$/, '');
		const index = cleanSource.lastIndexOf('/');
		return asDirectoryPath(index >= 0 ? cleanSource.slice(0, index + 1) : currentPath);
	};

	const moveOne = async (source: string, destFolder: string) => {
		const machine = selectedMachine;
		if (!machine || !currentWritable) return false;

		const cleanSource = normalizePath(source).replace(/\/$/, '');
		const fileName = cleanSource.split('/').pop() ?? '';
		const destination = joinPath(destFolder, fileName);

		if (!fileName || cleanSource === destination) return false;

		// Prevent moving a folder into itself or its own subtree
		const sourceDir = asDirectoryPath(cleanSource);
		if (asDirectoryPath(destFolder).startsWith(sourceDir)) return false;

		const result = await moveEntry(machine, cleanSource, destination);
		if ('error' in result) {
			toast.error(result.error);
			return false;
		} else {
			toast.success($i18n.t('Moved {{name}}', { name: fileName }));
			return true;
		}
	};

	const refreshAfterMove = async (sources: string[], destFolder: string) => {
		invalidateTreeCache(currentPath, destFolder, ...sources, ...sources.map(sourceParentPath));
		clearSelection();
		await refreshBrowser();
	};

	const handleMovePaths = async (sources: string[], destFolder: string) => {
		const context = dragContext;
		const movedSources: string[] = [];
		const roots = [...new Set(sources.map((path) => normalizePath(path).replace(/\/$/, '')))];
		for (const source of roots) {
			if (context !== dragContext) break;
			if (roots.some((parent) => parent !== source && source.startsWith(`${parent}/`))) continue;
			if (
				visibleEntries.find((entry) => entry.fullPath.replace(/\/$/, '') === source)?.writable ===
				false
			)
				continue;
			if (await moveOne(source, destFolder)) movedSources.push(source);
		}
		if (movedSources.length > 0 && context === dragContext) {
			await refreshAfterMove(movedSources, destFolder);
			onFilesMoved?.();
		}
	};

	// Rename
	const handleRename = async (oldPath: string, newName: string) => {
		const machine = selectedMachine;
		if (!machine || !newName || !currentWritable) return;

		const dir = oldPath.substring(0, oldPath.lastIndexOf('/') + 1) || currentPath;
		const destination = `${dir}${newName}`;

		if (oldPath === destination) return;

		const result = await moveEntry(machine, oldPath, destination);
		if ('error' in result) {
			toast.error(result.error);
		} else {
			toast.success($i18n.t('Renamed to {{name}}', { name: newName }));
		}
		invalidateTreeCache(currentPath, oldPath);
		await refreshBrowser();
	};

	// Multi-select
	let selectedEntries: Set<string> = new Set();
	let lastClickedIndex: number | null = null;
	let selectionMode = false;

	let selectingFiles = false;
	let keepSelectionToolbar = false;
	const selectFilesByDrag = (node: HTMLElement) => {
		let start: PointerEvent | null = null;
		let point: PointerEvent;
		let origin = { x: 0, y: 0 };
		let original = new Set<string>();
		let directory = '';
		let context = '';
		let armed = false;
		let timer: ReturnType<typeof setTimeout>;
		let frame = 0;
		let box: HTMLDivElement | null = null;
		let suppressClick = false;
		const finish = (cancelled = false) => {
			if (!start) return;
			if (cancelled && directory === currentPath && context === dragContext)
				selectedEntries = original;
			suppressClick = selectingFiles;
			selectingFiles = false;
			clearTimeout(timer);
			cancelAnimationFrame(frame);
			box?.remove();
			box = null;
			if (node.hasPointerCapture(start.pointerId)) node.releasePointerCapture(start.pointerId);
			start = null;
			document.removeEventListener('pointermove', move);
			document.removeEventListener('pointerup', end);
			document.removeEventListener('pointercancel', cancel);
			document.removeEventListener('touchmove', preventScroll);
			document.removeEventListener('keydown', keydown, true);
			window.removeEventListener('blur', cancel);
		};
		const update = () => {
			if (!start || !box) return;
			if (
				!active ||
				selectedFile ||
				isSearching ||
				directory !== currentPath ||
				context !== dragContext
			) {
				finish();
				return;
			}
			const viewport = node.getBoundingClientRect();
			if (point.clientX >= viewport.left && point.clientX <= viewport.right) {
				node.scrollTop +=
					point.clientY < viewport.top + 24 ? -8 : point.clientY > viewport.bottom - 24 ? 8 : 0;
			}
			const x =
				Math.max(0, Math.min(node.clientWidth, point.clientX - viewport.left)) + node.scrollLeft;
			const y =
				Math.max(0, Math.min(node.clientHeight, point.clientY - viewport.top)) + node.scrollTop;
			const left = Math.min(origin.x, x),
				top = Math.min(origin.y, y);
			const right = Math.max(origin.x, x),
				bottom = Math.max(origin.y, y);
			const screenLeft = Math.max(viewport.left, viewport.left + left - node.scrollLeft);
			const screenTop = Math.max(viewport.top, viewport.top + top - node.scrollTop);
			Object.assign(box.style, {
				left: `${screenLeft}px`,
				top: `${screenTop}px`,
				width: `${Math.max(0, Math.min(viewport.right, viewport.left + right - node.scrollLeft) - screenLeft)}px`,
				height: `${Math.max(0, Math.min(viewport.bottom, viewport.top + bottom - node.scrollTop) - screenTop)}px`
			});
			const next = new Set(start.shiftKey || start.metaKey || start.ctrlKey ? original : []);
			for (const row of node.querySelectorAll<HTMLElement>('[data-file-row]')) {
				const rect = row.getBoundingClientRect();
				const rx = rect.left - viewport.left + node.scrollLeft;
				const ry = rect.top - viewport.top + node.scrollTop;
				if (rx >= right || rx + rect.width <= left || ry >= bottom || ry + rect.height <= top)
					continue;
				const path = row.dataset.fileRow!;
				if ((start.metaKey || start.ctrlKey) && original.has(path)) next.delete(path);
				else next.add(path);
			}
			if (
				next.size !== selectedEntries.size ||
				[...next].some((path) => !selectedEntries.has(path))
			)
				selectedEntries = next;
			frame = requestAnimationFrame(update);
		};
		const move = (event: PointerEvent) => {
			if (!start || event.pointerId !== start.pointerId) return;
			point = event;
			if (Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) < 5) return;
			if (!armed) {
				finish();
				return;
			}
			if (box) return;
			selectingFiles = true;
			lastClickedIndex = null;
			node.setPointerCapture(event.pointerId);
			box = document.createElement('div');
			box.className = 'pointer-events-none fixed z-50 border border-blue-500/70 bg-blue-500/10';
			box.setAttribute('aria-hidden', 'true');
			document.body.appendChild(box);
			update();
		};
		const end = (event: PointerEvent) => {
			if (event.pointerId !== start?.pointerId) return;
			if (box) {
				point = event;
				cancelAnimationFrame(frame);
				update();
			}
			finish();
		};
		const cancel = () => finish(true);
		const keydown = (event: KeyboardEvent) => {
			if (event.key !== 'Escape') return;
			event.preventDefault();
			event.stopImmediatePropagation();
			cancel();
		};
		const preventScroll = (event: TouchEvent) => {
			if (event.touches.length > 1) cancel();
			else if (armed) event.preventDefault();
		};
		const begin = (event: PointerEvent) => {
			suppressClick = false;
			if (start) {
				cancel();
				return;
			}
			if (
				!event.isPrimary ||
				event.button !== 0 ||
				selectedFile ||
				comparison ||
				isSearching ||
				loading ||
				uploading ||
				creatingFile ||
				creatingFolder
			)
				return;
			if (
				!(event.target instanceof Element) ||
				event.target.closest(
					'button, input, textarea, a, [contenteditable="true"], [draggable="true"]'
				)
			)
				return;
			const rect = node.getBoundingClientRect();
			if (event.clientX >= rect.left + node.clientWidth) return;
			start = point = event;
			origin = {
				x: event.clientX - rect.left + node.scrollLeft,
				y: event.clientY - rect.top + node.scrollTop
			};
			original = new Set(selectedEntries);
			keepSelectionToolbar = original.size > 0;
			directory = currentPath;
			context = dragContext;
			closeDirectoryMenu();
			armed = event.pointerType !== 'touch';
			if (armed) event.preventDefault();
			else timer = setTimeout(() => (armed = true), 500);
			document.addEventListener('pointermove', move);
			document.addEventListener('pointerup', end);
			document.addEventListener('pointercancel', cancel);
			document.addEventListener('touchmove', preventScroll, { passive: false });
			document.addEventListener('keydown', keydown, true);
			window.addEventListener('blur', cancel);
		};
		const click = (event: MouseEvent) => {
			if (!suppressClick) return;
			suppressClick = false;
			event.preventDefault();
			event.stopImmediatePropagation();
		};
		const contextMenu = (event: MouseEvent) => {
			if (start?.pointerType !== 'touch') return;
			event.preventDefault();
			event.stopImmediatePropagation();
		};
		node.addEventListener('pointerdown', begin);
		node.addEventListener('click', click, true);
		node.addEventListener('contextmenu', contextMenu, true);
		return {
			destroy() {
				finish();
				node.removeEventListener('pointerdown', begin);
				node.removeEventListener('click', click, true);
				node.removeEventListener('contextmenu', contextMenu, true);
			}
		};
	};

	const dragAttachments = (event: DragEvent, path: string) => {
		if (!effectiveMachineId) return;
		const paths = selectedEntries.has(path) ? selectedEntries : new Set([path]);
		const attachments = visibleEntries
			.filter((entry) => entry.type === 'file' && paths.has(entry.fullPath))
			.map((entry) =>
				filesystemFile({ ...entry, path: entry.fullPath }, effectiveMachineId!, chatId ?? null)
			);
		if (attachments.length)
			event.dataTransfer?.setData('application/x-machine-file', JSON.stringify(attachments));
	};

	$: selectedCount = selectedEntries.size;
	// On a folder page the list scrolls under the floating composer, and the selection toolbar sits in its fade.
	const composerSpace = 'var(--folder-composer-space, 0px)';
	$: listPadding =
		!selectedFile && !isSearching && selectedCount > 0
			? `max(2.5rem, calc(${composerSpace} + 0.5rem))`
			: composerSpace;
	$: comparisonEntries = [...selectedEntries]
		.map((path) => visibleEntries.find((entry) => entry.fullPath === path))
		.filter((entry) => entry !== undefined);
	$: canCompare =
		selectedCount === 2 &&
		comparisonEntries.length === 2 &&
		comparisonEntries.every((entry) => entry.type === 'file');
	$: selectedEntriesWritable =
		currentWritable &&
		[...selectedEntries].every((path) => {
			const entry = visibleEntries.find((item) => item.fullPath === path);
			return entry?.writable !== false;
		});

	const clearSelection = () => {
		selectedEntries = new Set();
		lastClickedIndex = null;
		selectionMode = false;
	};

	const selectAll = () => {
		selectedEntries = new Set(visibleEntries.map((entry) => entry.fullPath));
		selectedEntries = selectedEntries; // trigger reactivity
	};

	const handleSelect = (entry: FileEntry, event: MouseEvent, path?: string, index?: number) => {
		const selectedPath = path ?? entryPath(currentPath, entry);
		const idx = index ?? visibleEntries.findIndex((row) => row.fullPath === selectedPath);
		if (idx < 0) return;
		const next = new Set(selectedEntries);
		const remove = next.has(selectedPath);
		const range = event.shiftKey && !remove && lastClickedIndex !== null;
		const from = range ? Math.min(lastClickedIndex!, idx) : idx;
		const to = range ? Math.max(lastClickedIndex!, idx) : idx;
		for (let i = from; i <= to; i++) {
			const row = visibleEntries[i];
			if (!row) continue;
			if (remove) next.delete(row.fullPath);
			else next.add(row.fullPath);
		}
		selectedEntries = next;
		if (!event.shiftKey || lastClickedIndex === null) lastClickedIndex = idx;
	};

	const enterSelectionMode = () => {
		selectionMode = true;
	};

	const bulkDelete = async () => {
		const machine = selectedMachine;
		if (!machine || !selectedEntriesWritable) return;

		const paths = [...selectedEntries];
		let ok = 0;
		for (const p of paths) {
			const result = await deleteEntry(machine, p.replace(/\/$/, ''));
			if (result) ok++;
		}
		toast[ok > 0 ? 'success' : 'error'](
			$i18n.t('Deleted {{ok}} of {{total}} items', { ok, total: paths.length })
		);
		invalidateTreeCache(currentPath, ...paths);
		clearSelection();
		await refreshBrowser();
	};

	const bulkDownload = async () => {
		const machine = selectedMachine;
		if (!machine || downloading) return;

		const paths = [...selectedEntries].map((p) => p.replace(/\/$/, ''));
		if (paths.length === 0) return;

		// Single file (not dir) — use the regular downloadFile path
		if (paths.length === 1 && ![...selectedEntries][0].endsWith('/')) {
			await downloadFile([...selectedEntries][0]);
			return;
		}

		downloading = true;
		const toastId = toast.loading($i18n.t('Preparing download...'), { duration: Infinity });
		try {
			// Archive everything into a single ZIP
			const result = await archiveFromMachine(machine, paths);
			if (!result) {
				toast.error($i18n.t('Download failed'));
				return;
			}
			const url = URL.createObjectURL(result.blob);
			const a = document.createElement('a');
			a.href = url;
			a.download = result.filename;
			a.click();
			URL.revokeObjectURL(url);
		} finally {
			toast.dismiss(toastId);
			downloading = false;
		}
	};

	// Escape to clear selection
	const handleKeydown = (e: KeyboardEvent) => {
		if (comparison) return;
		if (e.key === 'Escape' && selectedCount > 0) {
			e.preventDefault();
			clearSelection();
		}
	};

	// Click outside panel to clear selection
	const handleWindowClick = (e: MouseEvent) => {
		if (!active) return;
		// A close click may reach the window after its modal has already been destroyed.
		if (
			e.composedPath().some((node) => node instanceof Element && node.classList.contains('modal'))
		)
			return;
		if (directoryMenu) directoryMenu = null;
		if (
			!comparison &&
			selectedCount > 0 &&
			containerEl &&
			!e.composedPath().includes(containerEl)
		) {
			clearSelection();
		}
	};

	// Lifecycle
	onMount(() => {
		document.addEventListener('spreadsheetselection', captureSelection);
		showHidden = localStorage.getItem('fileNav:showHidden') === 'true';
		viewMode = localStorage.getItem('fileNav:viewMode') === 'grid' ? 'grid' : 'list';
		sortBy = (localStorage.getItem('fileNav:sortBy') as SortMode) ?? 'name';
		sortAsc = localStorage.getItem('fileNav:sortAsc') !== 'false';
		const machine = getMachine();

		let handledDisplayFile = false;

		const unsubFileNav = showFileNavPath.subscribe(async (request) => {
			if (
				onSelectDirectory ||
				!manageFileRequests ||
				!active ||
				!request ||
				!selectedMachine ||
				comparison
			)
				return;
			handledDisplayFile = true;
			showFileNavPath.set(null);
			let filePath = typeof request === 'string' ? request : request.path;
			const targetPage = typeof request === 'string' ? null : request.page;
			filePath = normalizePath(filePath);
			if (!isInsideFileRoot(filePath)) {
				await loadDir(fileRoot?.path ?? '/');
				return;
			}

			const lastSlash = filePath.lastIndexOf('/');
			const dir = lastSlash > 0 ? filePath.substring(0, lastSlash + 1) : '/';
			const fileName = filePath.substring(lastSlash + 1);

			// Always reload directory to ensure entries are fresh
			if (!(await protectBuffer())) return;
			const selector = effectiveMachineId,
				session = chatId;
			await loadDir(dir);
			if (selector !== effectiveMachineId || session !== chatId || currentPath !== dir || dirty)
				return;
			await tick();

			const entry = entries.find((e) => e.name === fileName);
			if (entry) {
				await openEntry(entry, { page: targetPage });
			} else {
				// File may not be in listing; open it directly
				await openEntry({ name: fileName, type: 'file', size: 0 }, { page: targetPage });
			}
		});

		const unsubFileNavDir = showFileNavDir.subscribe(async (filePath) => {
			if (
				onSelectDirectory ||
				!filePath ||
				!selectedMachine ||
				effectiveMachineId !== $selectedMachineId
			)
				return;
			showFileNavDir.set(null);
			filePath = normalizePath(filePath);
			if (!isInsideFileRoot(filePath)) {
				filePath = fileRoot?.path ?? '/';
			}

			const lastSlash = filePath.lastIndexOf('/');
			const dir = lastSlash > 0 ? filePath.substring(0, lastSlash + 1) : '/';
			// '/' means a command ran, so anything shown may have changed.
			const dirShown = filePath === '/' || dir === currentPath || expandedDirs.has(dir);
			if (!dirShown) invalidateTreeCache(dir);
			if (comparison) return;

			if (selectedFile) {
				// A live watcher already reloads the open file when it changes.
				if (selectedFile === filePath && !watcherConnected) {
					const fileName = selectedFile.split('/').pop() ?? '';
					await openEntry({ name: fileName, type: 'file', size: 0 }, { refresh: true });
				}
			} else if (dirShown && !watcherConnected) {
				await refreshBrowser();
			}
		});

		if (!handledDisplayFile && machine) {
			loading = true;

			void (async () => {
				const serverCwd = await getCwd(machine);
				if (disposed) return;
				const serverPath = applyCwd(serverCwd);
				savedPath =
					machineContext && machineContext.machineId === effectiveMachineId
						? machineContext.currentDirectory
						: folderDirectory || serverPath;
				savedPath = clampToFileRoot(savedPath);
				if (initialFile) {
					const path = normalizePath(initialFile.path);
					const slash = path.lastIndexOf('/');
					await loadDir(slash > 0 ? path.slice(0, slash + 1) : '/');
					await openEntry(
						entries.find((entry) => entry.name === path.slice(slash + 1)) ?? {
							name: path.slice(slash + 1),
							type: 'file',
							writable: currentWritable
						},
						{ page: initialFile.page }
					);
				} else {
					await loadDir(initialView?.directory ?? initialDirectory ?? savedPath, {
						restoreTree: true
					});
				}
				await restoreView();
			})();
		}

		mounted = true;

		const onKeyDown = (e: KeyboardEvent) => {
			if (e.key === 'Shift') shiftKey = true;
		};
		const onKeyUp = (e: KeyboardEvent) => {
			if (e.key === 'Shift') shiftKey = false;
		};
		const onBlur = () => (shiftKey = false);

		const onVisibilityChange = () => {
			if (
				active &&
				document.visibilityState === 'visible' &&
				!comparison &&
				!selectedFile &&
				selectedMachine &&
				!machineChatContextPending &&
				!loading
			) {
				loadDir(currentPath, { preserveTree: true });
			}
		};

		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);
		window.addEventListener('blur', onBlur);
		document.addEventListener('visibilitychange', onVisibilityChange);

		return () => {
			document.removeEventListener('spreadsheetselection', captureSelection);
			unsubFileNav();
			unsubFileNavDir();
			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);
			window.removeEventListener('blur', onBlur);
			document.removeEventListener('visibilitychange', onVisibilityChange);
		};
	});

	onDestroy(() => {
		stopWatching?.();
		++gitBaseGeneration;
		overwriteChoice?.(false);
		disposed = true;
		++loadGeneration;
		dirtyChoice?.resolve(false);
		clearMatchRequest();
		if (fileImageUrl) URL.revokeObjectURL(fileImageUrl);
		if (fileVideoUrl) URL.revokeObjectURL(fileVideoUrl);
		if (fileAudioUrl) URL.revokeObjectURL(fileAudioUrl);
	});
</script>

<ConfirmDialog
	show={!!overwriteChoice}
	title={$i18n.t('File changed on disk')}
	message={$i18n.t('This file changed on disk. Replace it with your edits?')}
	confirmLabel={$i18n.t('Replace')}
	on:confirm={() => {
		overwriteChoice?.(true);
		overwriteChoice = null;
	}}
	on:cancel={() => {
		overwriteChoice?.(false);
		overwriteChoice = null;
	}}
/>

<ConfirmDialog
	bind:show={showDeleteConfirm}
	on:confirm={() => {
		if (deleteTarget) {
			if (deleteTarget.path === '__bulk__') {
				bulkDelete();
			} else {
				handleDelete(deleteTarget.path, deleteTarget.name);
			}
			deleteTarget = null;
		}
	}}
>
	<p class="mb-2 text-sm text-base-700 dark:text-base-300 [overflow-wrap:anywhere]">
		{$i18n.t('Are you sure you want to delete "{{NAME}}"?', {
			NAME: deleteTarget?.name ?? ''
		})}
	</p>
	<p class="text-sm text-base-500">
		{$i18n.t('This action cannot be undone. Do you wish to continue?')}
	</p>
</ConfirmDialog>

<svelte:document
	on:selectionchange={captureSelection}
	on:focusin={(event) => {
		usingFileAsk = !!(event.target as Element)?.closest('[data-file-ask]');
	}}
/>

<svelte:window
	on:keydown={(event) => {
		if (!active) return;
		if (event.isComposing || event.keyCode === 229) return;
		if (event.key === 'Escape' && fileAsk) {
			fileAsk = null;
		} else handleKeydown(event);
	}}
	on:click={handleWindowClick}
	on:pointerdown|capture={(event) => {
		usingFileAsk = !!(event.target as Element)?.closest('[data-file-ask]');
		selectingWithPointer =
			event.button === 0 && !usingFileAsk && !!viewerRoot?.contains(event.target as Node);
		pendingSelection = undefined;
		if (fileAsk && !dirtyChoice && !usingFileAsk) fileAsk = null;
	}}
	on:pointerup={() => {
		if (!selectingWithPointer) return;
		selectingWithPointer = false;
		captureSelection(pendingSelection);
		pendingSelection = undefined;
	}}
	on:pointercancel={() => {
		selectingWithPointer = false;
		pendingSelection = undefined;
	}}
	on:blur={() => {
		selectingWithPointer = false;
		pendingSelection = undefined;
	}}
/>

{#if comparison}
	{#key comparison}
		<FileComparisonModal
			files={comparison.files}
			target={comparison.machine}
			onClose={closeComparison}
		/>
	{/key}
{/if}

{#if machineChatContextHidden}
	<div class="hidden"></div>
{:else if machineChatContextPending}
	<div class="flex-1 flex flex-col items-center justify-center p-6 text-center">
		<Icon name="terminal" strokeWidth={1.4} class="size-6 text-base-300 dark:text-base-600 mb-2" />
		<div class="text-xs text-base-500 dark:text-base-400">
			{$i18n.t('Start the chat to use this machine.')}
		</div>
	</div>
{:else if !selectedMachine}
	<div class="flex-1 flex flex-col items-center justify-center p-6 text-center">
		<Icon name="terminal" strokeWidth={1.4} class="size-6 text-base-300 dark:text-base-600 mb-2" />
		<div class="text-xs text-base-500 dark:text-base-400 mb-1">
			{$i18n.t('No machine configured.')}
		</div>
		<div class="text-[0.625rem] text-base-400 dark:text-base-500">
			{$i18n.t('Add your Open Terminal URL and API key in Settings → Integrations.')}
		</div>
	</div>
{:else}
	<div
		bind:this={containerEl}
		class="flex flex-col h-full min-h-0 min-w-0 relative"
		on:dragover={(e) => !isSearching && handleDragOver(e)}
		on:dragleave={(e) => {
			if (!(e.relatedTarget instanceof Node && e.currentTarget.contains(e.relatedTarget))) {
				isDragOver = false;
			}
		}}
		on:drop={(e) => !isSearching && handleDrop(e)}
		role="region"
		aria-label={$i18n.t('File browser')}
		tabindex="-1"
	>
		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{selectedFile ? '' : ((isSearching ? matchError : error) ?? '')}
		</div>
		{#if isDragOver && !isSearching}
			<div
				class="pointer-events-none absolute inset-0 z-10 bg-base-1000/[0.02] dark:bg-base-0/[0.02]"
				role="status"
			>
				<div
					class="absolute left-1/2 top-1/2 flex max-w-[calc(100%-1rem)] -translate-x-1/2 -translate-y-1/2 items-center gap-1.5 rounded-lg bg-base-0/95 px-2.5 py-1.5 text-xs text-base-600 shadow-sm ring-1 ring-base-1000/5 dark:bg-base-850/95 dark:text-base-300 dark:ring-base-0/10"
				>
					<Icon name="upload-tray" class="size-3.5" strokeWidth={1.5} />
					<span class="truncate">{$i18n.t('Drop to upload')}</span>
				</div>
			</div>
		{/if}

		<FileNavToolbar
			{dragContext}
			gitFile={currentGitFile}
			gitDiffOpen={showGitDiff}
			onToggleGitDiff={() => {
				showGitDiff = !showGitDiff;
				fileAsk = null;
			}}
			breadcrumbs={buildBreadcrumbs(currentPath, rootLabel)}
			{selectedFile}
			fileSize={openedFile?.size ?? pendingFile?.size}
			{loading}
			{showSearch}
			onToggleSearch={onSelectDirectory ? null : toggleSearch}
			writable={selectedFile ? selectedFileWritable : currentWritable}
			canGoBack={!initialFile && canGoBack}
			canGoForward={!initialFile && canGoForward}
			{sortBy}
			{sortAsc}
			showDateAdded
			{showHidden}
			viewMode={isSearching ? null : viewMode}
			onViewModeChange={changeViewMode}
			onGoBack={goBack}
			onGoForward={goForward}
			onNavigate={initialFile && onBrowseDirectory ? onBrowseDirectory : loadDir}
			onGoToPath={goToPath}
			listFolders={async (path) => {
				const machine = selectedMachine;
				const entries =
					treeCache.get(path) ?? (machine ? (await listFiles(machine, path))?.entries : null);
				return (entries ?? [])
					.filter((entry) => entry.type === 'directory')
					.map((entry) => cleanEntryName(entry.name));
			}}
			onRefresh={async () => {
				if (selectedFile) {
					const fileName = selectedFile.split('/').pop() ?? '';
					await refreshBrowser();
					openEntry(
						entries.find((entry) => entry.name === fileName) ?? {
							name: fileName,
							type: 'file',
							writable: currentWritable
						}
					);
				} else {
					refreshBrowser();
				}
			}}
			onNewFolder={startNewFolder}
			onNewFile={startNewFile}
			onUploadFiles={handleUploadFiles}
			onUploadFolder={() => openUploadPicker(true)}
			onDownloadDir={() => downloadFile(currentPath)}
			onMove={handleMovePaths}
			onSort={toggleSort}
			onToggleHidden={toggleHidden}
		>
			{#if isMarkdown && fileContent !== null}
				{#each [{ label: 'Editor', icon: 'pencil', raw: false }, { label: 'Source', icon: 'code', raw: true }] as mode}
					<Tooltip content={$i18n.t(mode.label)}>
						<button
							class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200 aria-pressed:text-base-900 dark:aria-pressed:text-base-0 disabled:opacity-30"
							aria-label={$i18n.t(mode.label)}
							aria-pressed={showRaw === mode.raw}
							on:click={() => {
								showRaw = mode.raw;
							}}
						>
							<Icon name={mode.icon} class="size-2.75" strokeWidth={1.4} />
						</button>
					</Tooltip>
				{/each}
				{#if !showRaw && !fileSearchTarget && !showGitDiff}
					<Dropdown align="end" sideOffset={4} closeOnSelect>
						<Tooltip content={$i18n.t('Outline')}>
							<button
								type="button"
								class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
								aria-label={$i18n.t('Outline')}
							>
								<Icon name="list" class="size-2.75" strokeWidth={1.4} />
							</button>
						</Tooltip>

						<div slot="content">
							<DropdownMenu
								className="min-w-[9.375rem] max-w-72 max-h-80 overflow-y-auto z-[9999999]"
							>
								{#each viewerRoot.querySelectorAll('h1, h2, h3, h4, h5, h6') as heading}
									<button
										type="button"
										class="select-none flex h-7 w-full items-center rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
										on:click={() => heading.scrollIntoView()}
									>
										<span
											class="truncate"
											style:padding-left={`${(Number(heading.tagName.slice(1)) - 1) * 12}px`}
											>{heading.textContent}</span
										>
									</button>
								{:else}
									<div class="px-2 py-1.5 text-xs text-base-500 dark:text-base-400">
										{$i18n.t('No results')}
									</div>
								{/each}
							</DropdownMenu>
						</div>
					</Dropdown>
				{/if}
			{:else if (isCsv || isHtml || isJson || isSvg || isNotebook) && fileContent !== null}
				<Tooltip content={showRaw ? $i18n.t('Preview') : $i18n.t('Source')}>
					<button
						class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
						on:click={async () => {
							if (!(await protectBuffer())) return;
							showRaw = !showRaw;
						}}
						aria-label={showRaw ? $i18n.t('Preview') : $i18n.t('Source')}
					>
						{#if showRaw}
							<Icon name="eye" class="size-2.75" strokeWidth={1.4} />
						{:else}
							<Icon name="code" class="size-2.75" strokeWidth={1.4} />
						{/if}
					</button>
				</Tooltip>
			{/if}
			{#if fileContent !== null}
				<Tooltip content={$i18n.t('Copy')}>
					<button
						class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
						on:click={async () => {
							if (await copyToClipboard(fileContent ?? '')) {
								toast.success($i18n.t('Copied to clipboard'));
							}
						}}
						aria-label={$i18n.t('Copy')}
					>
						<Icon name="copy" class="size-2.75" strokeWidth={1.4} />
					</button>
				</Tooltip>
			{/if}
			<Tooltip content={$i18n.t('Download')}>
				<button
					class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
					on:click={() => selectedFile && downloadFile(selectedFile)}
					aria-label={$i18n.t('Download')}
				>
					<Icon name="download" class="size-2.75" strokeWidth={1.4} />
				</button>
			</Tooltip>

			{#if getFileExt(selectedFile) === 'xlsx' && selectedMachine}
				<Tooltip content={$i18n.t('Save')}>
					<button
						type="button"
						class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200 disabled:opacity-30 disabled:hover:bg-transparent"
						on:click={() => commentPreviewRef?.save().catch((error) => toast.error(String(error)))}
						disabled={saving || !dirty || !selectedFileWritable}
						aria-label={$i18n.t('Save')}
					>
						{#if saving}
							<Spinner className="size-3.5" />
						{:else}
							<Icon name="check" class="size-2.75" strokeWidth={1.7} />
						{/if}
					</button>
				</Tooltip>
			{/if}

			{#if isTextFile}
				{#if isHtml && showRaw}
					<Tooltip content={$i18n.t('Save')}>
						<button
							class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200 disabled:opacity-30 disabled:hover:bg-transparent"
							on:click={() =>
								filePreviewRef?.saveCodeFile().catch((error) => toast.error(String(error)))}
							disabled={saving || !selectedFileWritable}
							aria-label={$i18n.t('Save')}
						>
							{#if saving}
								<Spinner className="size-3.5" />
							{:else}
								<Icon name="check" class="size-2.75" strokeWidth={1.7} />
							{/if}
						</button>
					</Tooltip>
				{:else if isHtml}
					<!-- HTML preview mode: no edit/save buttons -->
				{:else if isMarkdown}
					<Tooltip content={$i18n.t('Save')}>
						<button
							class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200 disabled:opacity-30 disabled:hover:bg-transparent"
							on:click={() =>
								filePreviewRef?.saveCodeFile().catch((error) => toast.error(String(error)))}
							disabled={saving || !selectedFileWritable}
							aria-label={$i18n.t('Save')}
						>
							{#if saving}
								<Spinner className="size-3.5" />
							{:else}
								<Icon name="check" class="size-2.75" strokeWidth={1.7} />
							{/if}
						</button>
					</Tooltip>
				{:else if showRaw || (!isCsv && !isJson && !isSvg && !isNotebook) || dirty}
					<Tooltip content={$i18n.t('Save')}>
						<button
							class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200 disabled:opacity-30 disabled:hover:bg-transparent"
							on:click={() =>
								filePreviewRef?.saveCodeFile().catch((error) => toast.error(String(error)))}
							disabled={saving || !selectedFileWritable}
							aria-label={$i18n.t('Save')}
						>
							{#if saving}
								<Spinner className="size-3.5" />
							{:else}
								<Icon name="check" class="size-2.75" strokeWidth={1.7} />
							{/if}
						</button>
					</Tooltip>
				{/if}
			{/if}
		</FileNavToolbar>

		{#if !selectedFile && showSearch}
			<div
				class="flex h-8 shrink-0 items-center gap-1.5 border-b border-base-200/40 px-3 dark:border-base-850/20"
			>
				<Icon name="search" strokeWidth={1.5} class="size-3.25 shrink-0 text-base-400" />
				<input
					bind:this={searchInput}
					type="text"
					class="min-w-0 flex-1 border-none bg-transparent text-xs text-base-800 outline-none placeholder:text-base-400 dark:text-base-200 dark:placeholder:text-base-600"
					placeholder={$i18n.t('Search files and contents')}
					aria-label={$i18n.t('Search files and contents')}
					bind:value={searchQuery}
					on:keydown={(event) => {
						if (event.isComposing || event.keyCode === 229) return;
						if (event.key === 'Escape') {
							event.preventDefault();
							event.stopPropagation();
							void toggleSearch();
						}
					}}
				/>
				{#if searchQuery}
					<button
						class="flex shrink-0 items-center text-base-400 transition hover:text-base-600 dark:hover:text-base-300"
						on:click={() => {
							searchQuery = '';
							searchInput?.focus();
						}}
						aria-label={$i18n.t('Clear search')}
					>
						<Icon name="xmark" class="size-2.75" strokeWidth={1.5} />
					</button>
				{/if}
			</div>
		{/if}

		{#if pinnedComparison}
			<div class="flex shrink-0 items-center gap-2 px-3 py-1.5 text-xs text-base-500">
				<Tooltip content={pinnedComparison.path}>
					<span class="block max-w-[16rem] truncate"
						>{$i18n.t('Comparing with {{name}}', { name: pinnedComparison.name })}</span
					>
				</Tooltip>
				<button
					type="button"
					class="shrink-0 hover:text-base-900 dark:hover:text-base-0"
					aria-label={$i18n.t('Clear comparison selection')}
					on:click={() => (pinnedComparison = null)}><Icon name="xmark" class="size-3" /></button
				>
			</div>
		{/if}

		{#if diskChanged}<div
				role="status"
				class="flex flex-wrap items-center gap-2 px-2 py-1.5 text-xs text-base-500 dark:text-base-400"
			>
				{$i18n.t('File updated on disk. Your local changes are preserved.')}
				<button
					class="underline"
					on:click={() => openEntry({ name: selectedFile!.split('/').pop()!, type: 'file' })}
					>{$i18n.t('Reload')}</button
				>
				<button
					class="underline"
					on:click={() =>
						(commentPreviewRef ?? filePreviewRef).save().catch((e) => toast.error(String(e)))}
					>{$i18n.t('Save local changes')}</button
				>
			</div>{/if}
		<!-- Content -->
		<div
			bind:this={viewerRoot}
			use:selectFilesByDrag
			class="flex-1 overflow-y-auto min-h-0 min-w-0"
			style:padding-bottom={listPadding}
			on:scroll|capture={() => {
				if (!usingFileAsk) fileAsk = null;
			}}
			on:click={(e) => {
				closeDirectoryMenu();
				if (
					!comparison &&
					selectedCount > 0 &&
					(e.target === e.currentTarget ||
						(e.target instanceof Element && e.target.matches('[data-file-list]')))
				)
					clearSelection();
			}}
			on:contextmenu={(e) => {
				if (selectingFiles) {
					e.preventDefault();
					return;
				}
				if (comparison || selectedFile || isSearching) return;
				if ((e.target as HTMLElement)?.closest('[data-file-row]')) return;
				e.preventDefault();
				directoryMenu = { x: e.clientX, y: e.clientY };
			}}
		>
			{#if selectedFile !== null}
				{#if showGitDiff}
					<FileGitDiff
						target={gitTarget}
						root={gitStatus?.root ?? currentPath}
						file={currentGitFile}
						active={active && !fileLoading}
						mode={gitDiffMode}
						hideWhitespace={gitHideWhitespace}
						resourceVersion={commentGeneration}
					/>
				{/if}
				<div class="h-full" class:hidden={showGitDiff}>
					{#if supportsComments(selectedFile) && selectedMachine}
						{#key `${selectedMachine.baseUrl}|${selectedMachine.context.modelId}|${selectedMachine.key}|${chatId}|${selectedFile}|${commentGeneration}`}
							<CommentFilePreview
								bind:this={commentPreviewRef}
								bind:dirty
								bind:saving
								readOnly={!selectedFileWritable}
								onSaved={(preview) => {
									diskChanged = false;
									selectedFileVersion = '';
									onViewChange?.({ ...captureView(), preview, dirty: preview?.dirty ?? false });
								}}
								path={selectedFile}
								target={selectedMachine}
								targetPage={documentTargetPage}
								initialSheet={selectedExcelSheet}
								onReady={() => {
									openedFile = pendingFile;
									publishFile();
								}}
								bind:currentSlide
								bind:sheet={selectedExcelSheet}
							/>
						{/key}
					{:else}
						<FilePreview
							{gitBaseContent}
							bind:this={filePreviewRef}
							bind:showRaw
							bind:saving
							bind:dirty
							{chatId}
							resourceVersion={commentGeneration}
							onLocalLink={(path) =>
								onOpenFile ? onOpenFile(path) : showFileNavPath.set({ path })}
							bind:currentSlide
							{selectedFile}
							readOnly={!selectedFileWritable}
							{fileLoading}
							{fileImageUrl}
							{fileVideoUrl}
							{fileAudioUrl}
							{filePdfData}
							{fileSqliteData}
							{fileModelData}
							{fileDocxData}
							{fileContent}
							{fileOfficeSlides}
							targetPage={documentTargetPage}
							searchTarget={fileSearchTarget}
							target={selectedMachine}
							overlay={overlay || isDraggingHandle}
							onSave={saveFile}
						/>
					{/if}
				</div>
			{:else}
				{#if isSearching}
					{#if matchLoading}
						<div class="flex h-full items-center justify-center">
							<Spinner className="size-3.5 text-base-400 dark:text-base-500" />
						</div>
					{:else if matchError}
						<div class="flex h-full items-center justify-center p-6 text-center">
							<div class="text-xs text-base-400 dark:text-base-500">{matchError}</div>
						</div>
					{:else if !matchResults?.length}
						<div class="flex h-full items-center justify-center p-6 text-center">
							<div class="text-xs text-base-400 dark:text-base-500">{$i18n.t('No matches')}</div>
						</div>
					{:else}
						{#if filenameMatches.length > 0}
							<div
								class="px-2 pt-1 pb-0.5 text-[0.625rem] font-medium uppercase tracking-wide text-base-400 dark:text-base-600"
							>
								{$i18n.t('Filename matches')}
							</div>
							{#each filenameMatches as match (match.path)}
								<button
									class="flex h-7 w-full items-center gap-2 rounded-lg px-2 text-start transition-colors duration-75 hover:bg-base-50 dark:hover:bg-base-0/4"
									on:click={() => openFileMatch(match)}
								>
									<FileTypeIcon name={match.name} type={match.type} />
									<span class="min-w-0 flex-1 truncate text-xs text-base-800 dark:text-base-200">
										{match.name}
										{#if relativeParentPath(match.relative_path)}
											<span class="ms-1.5 text-[0.6875rem] text-base-400 dark:text-base-600">
												{relativeParentPath(match.relative_path)}
											</span>
										{/if}
									</span>
								</button>
								{#if match.content_matches.length > 0}
									{@const preview = match.content_matches[0]}
									<button
										class="flex h-6 w-full items-center gap-2 rounded-lg ps-8 pe-2 text-start transition-colors duration-75 hover:bg-base-50 dark:hover:bg-base-0/4"
										on:click={() => openContentMatch(match, preview)}
									>
										<span
											class="w-6 shrink-0 text-end font-mono text-[0.625rem] text-base-400 dark:text-base-600"
											>{preview.line}</span
										>
										<span
											class="min-w-0 flex-1 truncate font-mono text-[0.6875rem] text-base-500 dark:text-base-500"
											>{preview.text}</span
										>
										{#if match.content_matches.length > 1}
											<span class="shrink-0 text-[0.625rem] text-base-400 dark:text-base-600">
												+{match.content_matches.length - 1}
											</span>
										{/if}
									</button>
								{/if}
							{/each}
						{/if}

						{#if contentOnlyMatches.length > 0}
							<div
								class="px-2 pt-2 pb-0.5 text-[0.625rem] font-medium uppercase tracking-wide text-base-400 dark:text-base-600"
							>
								{$i18n.t('Content matches')}
							</div>
							{#each contentOnlyMatches as match (match.path)}
								<button
									class="flex h-7 w-full items-center gap-2 rounded-lg px-2 text-start transition-colors duration-75 hover:bg-base-50 dark:hover:bg-base-0/4"
									on:click={() => openFileMatch(match)}
								>
									<FileTypeIcon name={match.name} type={match.type} />
									<span class="min-w-0 flex-1 truncate text-xs text-base-800 dark:text-base-200">
										{match.name}
										{#if relativeParentPath(match.relative_path)}
											<span class="ms-1.5 text-[0.6875rem] text-base-400 dark:text-base-600">
												{relativeParentPath(match.relative_path)}
											</span>
										{/if}
									</span>
								</button>
								{#if match.content_matches.length > 0}
									{@const preview = match.content_matches[0]}
									<button
										class="flex h-6 w-full items-center gap-2 rounded-lg ps-8 pe-2 text-start transition-colors duration-75 hover:bg-base-50 dark:hover:bg-base-0/4"
										on:click={() => openContentMatch(match, preview)}
									>
										<span
											class="w-6 shrink-0 text-end font-mono text-[0.625rem] text-base-400 dark:text-base-600"
											>{preview.line}</span
										>
										<span
											class="min-w-0 flex-1 truncate font-mono text-[0.6875rem] text-base-500 dark:text-base-500"
											>{preview.text}</span
										>
										{#if match.content_matches.length > 1}
											<span class="shrink-0 text-[0.625rem] text-base-400 dark:text-base-600">
												+{match.content_matches.length - 1}
											</span>
										{/if}
									</button>
								{/if}
							{/each}
						{/if}

						{#if nextMatchOffset !== null}
							<div use:loadMoreOnVisible class="flex h-8 items-center justify-center">
								{#if matchLoadingMore}
									<Spinner className="size-3" />
								{:else if matchLoadMoreError}
									<button
										class="text-[0.6875rem] text-base-400 transition-colors duration-75 hover:text-base-600 dark:text-base-600 dark:hover:text-base-400"
										on:click={() => {
											matchLoadMoreError = false;
											void loadMoreMatches();
										}}>{$i18n.t('Retry')}</button
									>
								{/if}
							</div>
						{/if}
					{/if}
				{:else if uploading}
					<div
						class="flex h-full items-center justify-center gap-2 p-4 text-center text-xs text-base-500"
					>
						<Spinner className="size-4" />
						{$i18n.t('Uploading...')}
					</div>
				{:else if loading || (effectiveMachineId && $machines === null)}
					<div class="flex h-full items-center justify-center">
						<Spinner className="size-3.5 text-base-400 dark:text-base-500" />
					</div>
				{:else if error}
					<div class="flex h-full items-center justify-center p-4 text-center text-xs">{error}</div>
				{:else if visibleEntries.length === 0 && !creatingFolder && !creatingFile}
					<div class="flex h-full items-center justify-center p-6 text-center">
						<div class="text-xs text-base-400 dark:text-base-500">
							{$i18n.t('This folder is empty')}
						</div>
					</div>
				{/if}

				{#if !isSearching && !loading && !error && !uploading && !(effectiveMachineId && $machines === null)}
					{#if seen && (visibleEntries.length > 0 || creatingFolder || creatingFile)}
						<ul
							data-file-list
							class={viewMode === 'grid'
								? 'grid grid-cols-[repeat(auto-fill,minmax(min(80px,100%),1fr))] gap-1 p-2'
								: ''}
						>
							{#if creatingFolder}
								<li
									class={viewMode === 'grid'
										? 'order-last flex h-24 min-w-0 flex-col items-center gap-0.5 rounded-xl px-1 py-2'
										: 'flex h-7 items-center gap-1.5 ps-[26px] pe-2'}
								>
									{#if viewMode === 'grid'}
										<FileGridIcon
											entry={{ name: newFolderName, type: 'directory' }}
											itemCount={0}
										/>
									{:else}
										<FileTypeIcon name={newFolderName} type="directory" />
									{/if}
									<input
										bind:this={newFolderInput}
										bind:value={newFolderName}
										class={viewMode === 'grid'
											? 'w-full min-w-0 rounded bg-transparent py-0.5 text-center text-xs text-base-800 outline-hidden ring-1 ring-blue-500 dark:text-base-200'
											: 'min-w-0 flex-1 bg-transparent py-0.5 text-xs outline-hidden'}
										placeholder={$i18n.t('Folder name')}
										aria-label={$i18n.t('Folder name')}
										on:keydown={(e) => {
											if (e.isComposing || e.keyCode === 229) return;
											if (e.key === 'Enter') submitNewFolder();
											if (e.key === 'Escape') {
												creatingFolder = false;
												newFolderName = '';
											}
										}}
										on:blur={submitNewFolder}
									/>
								</li>
							{/if}
							{#if creatingFile}
								<li
									class={viewMode === 'grid'
										? 'order-last flex h-24 min-w-0 flex-col items-center gap-0.5 rounded-xl px-1 py-2'
										: 'flex h-7 items-center gap-1.5 ps-[26px] pe-2'}
								>
									{#if viewMode === 'list'}
										<FileTypeIcon name={newFileName} type="file" />
									{:else}
										<FileGridIcon entry={{ name: newFileName, type: 'file' }} />
									{/if}
									<input
										bind:this={newFileInput}
										bind:value={newFileName}
										class={viewMode === 'grid'
											? 'w-full min-w-0 rounded bg-transparent py-0.5 text-center text-xs text-base-800 outline-hidden ring-1 ring-blue-500 dark:text-base-200'
											: 'min-w-0 flex-1 bg-transparent py-0.5 text-xs outline-hidden'}
										placeholder={$i18n.t('File name')}
										aria-label={$i18n.t('File name')}
										on:keydown={(e) => {
											if (e.isComposing || e.keyCode === 229) return;
											if (e.key === 'Enter') submitNewFile();
											if (e.key === 'Escape') {
												creatingFile = false;
												newFileName = '';
											}
										}}
										on:blur={submitNewFile}
									/>
								</li>
							{/if}
							{#each visibleEntries as entry (entry.fullPath)}
								<FileEntryRow
									{dragContext}
									{entry}
									gitFile={treeGitStatuses.get(gitTreePath(entry.fullPath)) ?? null}
									{viewMode}
									currentPath={entry.parentPath}
									fullPath={entry.fullPath}
									depth={entry.depth}
									rowIndex={entry.rowIndex}
									expanded={expandedDirs.has(entry.fullPath)}
									loadingChildren={loadingDirs.has(entry.fullPath)}
									folderContentsVersion={loadGeneration}
									target={selectedMachine}
									machineSessionId={chatId ?? undefined}
									selected={selectedEntries.has(entry.fullPath)}
									{selectionMode}
									selectedPaths={selectedEntries}
									onDragStart={dragAttachments}
									onOpen={(row) =>
										openEntry({
											...row,
											fullPath: entry.fullPath,
											parentPath: entry.parentPath,
											depth: entry.depth,
											rowIndex: entry.rowIndex
										})}
									onSelectForComparison={() => (pinnedComparison = comparisonFile(entry))}
									comparisonPath={pinnedComparison?.path ?? null}
									onCompareWithSelected={pinnedComparison
										? () => {
												if (pinnedComparison)
													openComparison([pinnedComparison, comparisonFile(entry)]);
											}
										: undefined}
									onDownload={downloadFile}
									onNewFolder={startNewFolderIn}
									onNewFile={startNewFileIn}
									onDelete={requestDelete}
									onMove={handleMovePaths}
									onRename={handleRename}
									onSelect={handleSelect}
									onLongPress={enterSelectionMode}
									onToggleExpand={toggleExpand}
									showDate={sortBy === 'date' || sortBy === 'created'}
									dateField={sortBy === 'created' ? 'created' : 'modified'}
									{showHidden}
									parentWritable={currentWritable}
								/>
							{/each}
						</ul>
					{/if}
				{/if}
			{/if}
		</div>

		<!-- Float above the list footer without moving the rows. -->
		{#if !selectedFile && !isSearching && (selectingFiles ? keepSelectionToolbar : selectedCount > 0)}
			<!-- Above the folder composer's fade, which is painted later at z-10. -->
			<div class="relative z-20 h-0 shrink-0">
				<!-- A centred 1.5rem pill, 1rem off the list's bottom, or on a folder page 1rem above
				the input, inside the top of the composer's 2rem fade. -->
				<div
					class="pointer-events-none absolute inset-x-0 flex justify-center px-2"
					style:bottom="max(1rem, calc({composerSpace} - 1rem))"
				>
					<div
						class="pointer-events-auto min-w-0 rounded-full bg-base-0 shadow-sm ring-1 ring-base-100 dark:bg-base-850 dark:ring-base-800"
					>
						<BulkActionBar
							count={selectedCount}
							{canCompare}
							onCompare={() => {
								if (canCompare)
									openComparison([
										comparisonFile(comparisonEntries[0]),
										comparisonFile(comparisonEntries[1])
									]);
							}}
							canDelete={selectedEntriesWritable}
							onDelete={() => {
								deleteTarget = { path: '__bulk__', name: `${selectedCount} items` };
								showDeleteConfirm = true;
							}}
							onDownload={bulkDownload}
							onSelectAll={selectAll}
							onClear={clearSelection}
						/>
					</div>
				</div>
			</div>
		{/if}

		{#if onSelectDirectory}
			<div class="shrink-0 border-t border-base-200/40 pt-3 dark:border-base-850/20">
				{#if gitAvailable && showCloneRepository && selectedMachine}
					{#key `${effectiveMachineId}:${chatId}`}
						<CloneRepository
							machine={selectedMachine}
							directory={currentPath}
							disabled={loading || !!error || !savedPathLoaded || !currentWritable}
							onCancel={() => (showCloneRepository = false)}
							onCloned={async (path) => {
								const selector = effectiveMachineId,
									session = chatId;
								showCloneRepository = false;
								await loadDir(path);
								if (!disposed && selector === effectiveMachineId && session === chatId)
									onSelectDirectory?.(path);
							}}
						/>
					{/key}
				{:else}
					<div class="flex items-center justify-end gap-2 px-2">
						{#if gitAvailable}
							<button
								type="button"
								class="me-auto flex h-7 items-center gap-1.5 rounded-lg px-2 text-xs hover:bg-base-100 disabled:cursor-not-allowed disabled:opacity-50 dark:hover:bg-base-850"
								disabled={loading ||
									!!error ||
									!savedPathLoaded ||
									!currentWritable ||
									!!selectedFile}
								on:click={() => (showCloneRepository = true)}
							>
								<Icon name="git-branch" class="size-3.5" />
								{$i18n.t('Clone repository')}
							</button>
						{/if}
						<button
							type="button"
							class="flex h-7 items-center rounded-lg bg-base-900 px-2 text-xs text-base-0 hover:bg-base-1000 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
							disabled={loading || !!error || !savedPathLoaded || !!selectedFile}
							on:click={() => onSelectDirectory?.(currentPath)}
							>{$i18n.t('Use this directory')}</button
						>
					</div>
				{/if}
			</div>
		{/if}

		<!-- Read-only session output -->
		{#if showTerminalDock && !onSelectDirectory}
			<div
				class:hidden={!hasSessions}
				class="shrink-0 border-t border-base-200/40 dark:border-base-850/20"
			>
				{#if terminalExpanded}
					<!-- Drag handle (at top of panel) -->
					<!-- svelte-ignore a11y-no-static-element-interactions -->
					<div
						class="relative cursor-row-resize touch-none group"
						on:pointerdown={(event) => {
							if (event.button !== 0) return;
							event.preventDefault();
							(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
							isDraggingHandle = true;
							resizeY = event.clientY;
							resizeHeight = terminalHeight;
						}}
						on:pointermove={(event) => {
							if (!isDraggingHandle) return;
							const maxH = containerEl ? containerEl.clientHeight - 100 : 500;
							terminalHeight = Math.max(80, Math.min(maxH, resizeHeight + resizeY - event.clientY));
						}}
						on:pointerup={() => (isDraggingHandle = false)}
						on:pointercancel={() => (isDraggingHandle = false)}
						on:lostpointercapture={() => (isDraggingHandle = false)}
					>
						<div
							class="h-px bg-transparent group-hover:bg-base-1000/10 dark:group-hover:bg-base-0/10 transition"
						/>
						<div class="absolute inset-x-0 -top-1.5 -bottom-1.5" />
					</div>
				{/if}

				{#key JSON.stringify([chatId, effectiveMachineId, modelId])}
					<TerminalDock
						{modelId}
						machineId={effectiveMachineId}
						{active}
						bind:hasSessions
						overlay={overlay || isDraggingHandle}
						bind:expanded={terminalExpanded}
						height={terminalHeight}
						{chatId}
					/>
				{/key}
			</div>
		{/if}

		<input
			bind:this={directoryUploadInput}
			type="file"
			multiple
			hidden
			on:change={async () => {
				if (!currentWritable || !directoryUploadInput?.files?.length) return;
				await handleUploadFiles(Array.from(directoryUploadInput.files));
				directoryUploadInput.value = '';
			}}
		/>

		{#if directoryMenu}
			<div
				use:positionDirectoryMenu={directoryMenu}
				class="fixed z-[9999999]"
				on:click|stopPropagation
			>
				<DropdownMenu className="min-w-[9.375rem]">
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							closeDirectoryMenu();
							refreshBrowser();
						}}
					>
						<Icon name="refresh" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('Refresh')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100 disabled:opacity-40"
						disabled={!currentWritable}
						on:click={() => {
							closeDirectoryMenu();
							startNewFile();
						}}
					>
						<Icon name="file-plus" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('New File')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100 disabled:opacity-40"
						disabled={!currentWritable}
						on:click={() => {
							closeDirectoryMenu();
							startNewFolder();
						}}
					>
						<Icon name="folder-plus" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('New Folder')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition disabled:opacity-40 disabled:hover:bg-transparent"
						disabled={!currentWritable}
						on:click={() => {
							closeDirectoryMenu();
							openUploadPicker();
						}}
					>
						<Icon name="upload-tray" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('Upload')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition disabled:opacity-40 disabled:hover:bg-transparent"
						disabled={!currentWritable}
						on:click={() => {
							closeDirectoryMenu();
							openUploadPicker(true);
						}}
					>
						<Icon name="folder-upload" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('Upload Folder')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							closeDirectoryMenu();
							downloadFile(currentPath);
						}}
					>
						<Icon name="download-tray" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('Download')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							closeDirectoryMenu();
							toggleHidden();
						}}
					>
						<Icon name={showHidden ? 'eye-off' : 'eye'} class="size-3.5" strokeWidth={1.5} />
						<span>{showHidden ? $i18n.t('Hide Hidden Files') : $i18n.t('Show Hidden Files')}</span>
					</button>
				</DropdownMenu>
			</div>
		{/if}
	</div>
{/if}

{#if fileAsk}
	{#key fileAsk.anchor}
		<form
			use:positionFileAsk={fileAsk.anchor}
			data-file-ask
			class="fixed z-50 w-80 max-w-[calc(100vw-1.5rem)] rounded-2xl bg-base-0 pt-3 ps-3 pe-2 pb-2 shadow-[0_16px_40px_-28px_rgba(0,0,0,0.55)] ring-1 ring-base-1000/5 dark:bg-base-850 dark:text-base-0 dark:ring-base-0/10"
			aria-label={$i18n.t('Ask about this file')}
			on:submit|preventDefault={submitFileAsk}
		>
			{#if fileAsk.text}
				<blockquote
					class="mb-2 border-s-2 border-base-200 ps-2 text-xs leading-4 text-base-500 dark:border-base-700 dark:text-base-400"
				>
					<span class="line-clamp-3 whitespace-pre-wrap break-words">{fileAsk.text}</span>
				</blockquote>
			{/if}
			<div class="flex items-center gap-1.5">
				<textarea
					id="file-ask-input"
					rows="1"
					class="min-w-0 flex-1 resize-none border-0 bg-transparent p-0 text-sm leading-5 text-base-700 outline-none placeholder:text-base-400 focus:ring-0 dark:text-base-300 dark:placeholder:text-base-500"
					placeholder={$i18n.t('Ask or edit…')}
					aria-label={$i18n.t('Ask or edit…')}
					bind:value={fileAskInput}
					on:input={(event) => {
						event.currentTarget.style.height = 'auto';
						event.currentTarget.style.height = `${Math.min(96, event.currentTarget.scrollHeight)}px`;
					}}
					on:keydown={(event) => {
						if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
							event.preventDefault();
							submitFileAsk();
						}
					}}
				/>
				<button
					type="submit"
					disabled={asking || !fileAskInput.trim()}
					aria-label={$i18n.t('Send')}
					class="flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-full transition-colors {fileAskInput.trim()
						? 'bg-base-1000 text-base-0 hover:bg-base-900 dark:bg-base-0 dark:text-base-1000 dark:hover:bg-base-100'
						: 'bg-base-200 text-base-0 dark:bg-base-700 dark:text-base-900'}"
				>
					{#if asking}<Spinner className="size-3.5" />{:else}<ArrowRight
							className="size-3.5 -rotate-90"
						/>{/if}
				</button>
			</div>
		</form>
	{/key}
{/if}
<!-- Retired save prompts: keep their translations.
{$i18n.t('Save and send')}
{$i18n.t('Save your changes before continuing?')}
-->
<ConfirmDialog
	show={dirtyChoice !== null}
	confirmFirst
	primaryAction={dirtyChoice?.sending ? 'confirm' : 'cancel'}
	title={$i18n.t('Unsaved changes')}
	message={dirtyChoice?.sending
		? $i18n.t('Save your changes before sending?')
		: $i18n.t('Discard unsaved changes and continue?')}
	on:confirm={() => dirtyChoice?.resolve(true)}
	on:cancel={() => dirtyChoice?.resolve(false)}
/>
