<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { updateFolderChatLists } from '$lib/stores/folderStates';
	import { closeChatTabs } from '$lib/stores/chatViewStates';
	import { getPageContext, onTabAttach, onTabLeave } from '$lib/utils/page';
	import type { AppLayoutContext } from '$lib/types';
	const { goto, url: pageUrl, tab: pageTab } = getPageContext();

	import CommentButton from '$lib/components/comments/CommentButton.svelte';
	import {
		commentSelectionDraft,
		commentSurface,
		contentHash,
		noteCommentText,
		selectedComment
	} from '$lib/components/comments/anchors';
	import {
		baseModels,
		config,
		mobile,
		models,
		settings,
		showSidebar,
		socket,
		user,
		WEBUI_NAME,
		folders
	} from '$lib/stores';
	import CommentsPanel, {
		type CommentsRequest
	} from '$lib/components/comments/CommentsPanel.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { v4 as uuidv4 } from 'uuid';
	import DOMPurify from 'dompurify';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	import { toast } from 'svelte-sonner';

	import { onNavigate } from '$app/navigation';

	import dayjs from '$lib/dayjs';
	import calendar from 'dayjs/plugin/calendar';
	import duration from 'dayjs/plugin/duration';
	import relativeTime from 'dayjs/plugin/relativeTime';

	dayjs.extend(calendar);
	dayjs.extend(duration);
	dayjs.extend(relativeTime);

	import {
		resolveDefaultModelIds,
		compressImage,
		copyToClipboard,
		decodeString,
		convertHeicToJpeg,
		isHeicImage
	} from '$lib/utils';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import { uploadFile } from '$lib/apis/files';
	import { generateOpenAIChatCompletion } from '$lib/apis/openai';

	import { getNoteContentExtensions } from './extensions';
	import { contentFiles, downloadNote } from './utils';
	import NoteTabs from './NoteTabs.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import ChevronLeft from '../icons/ChevronLeft.svelte';
	import ChevronRight from '../icons/ChevronRight.svelte';
	import FolderIcon from '../icons/Folder.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import type { NotePage, NotePageOperation } from '$lib/apis/notes';

	import Chat from '$lib/components/chat/Chat.svelte';

	import NotePanel from '$lib/components/notes/NotePanel.svelte';
	import AccessControlModal from '$lib/components/workspace/common/AccessControlModal.svelte';

	import {
		deleteNoteById,
		createNoteChatById,
		getNoteById,
		getNoteChatsById,
		updateNoteById,
		updateNoteFolderIdById,
		updateNotePages,
		updateNoteAccessGrants,
		getNoteGraph,
		getNoteTags,
		type NoteGraph
	} from '$lib/apis/notes';
	import { deleteChatById } from '$lib/apis/chats';
	import { refreshFolderChatLists } from '$lib/stores/chatList';
	import { isPinned, pins, refreshPins, togglePin } from '$lib/stores/pins';

	import RichTextInput from '../common/RichTextInput.svelte';
	import { NoteLinkSuggestion } from '../common/RichTextInput/NoteLink';
	import Hashtag from '../common/RichTextInput/Hashtag';
	import SuggestionList from '../common/RichTextInput/SuggestionList.svelte';
	import { getSuggestionRenderer } from '../common/RichTextInput/suggestions';
	import { createNoteDirectory, noteHref, pageBlocks, pageTitle, type NoteTarget } from './links';
	import { noteMarkdownToHtml } from './markdown';
	import { DOMSerializer, Node as PMNode } from 'prosemirror-model';
	import NoteSidePanel from './NoteSidePanel.svelte';
	import NoteProperties, { type NoteProperty } from './NoteProperties.svelte';
	import NotePalette, { type NoteCommand } from './NotePalette.svelte';
	import NoteHistory from './NoteHistory.svelte';
	import NoteLinkPreview from './NoteLinkPreview.svelte';
	import { fileUploadsKey, noteHtmlToDoc } from '../common/RichTextInput/FileAttachment';
	import Spinner from '../common/Spinner.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';

	import ChatParticipants from '../common/ChatParticipants.svelte';

	import FilesOverlay from '../chat/MessageInput/FilesOverlay.svelte';
	import NoteMenu from './Notes/NoteMenu.svelte';
	import EllipsisHorizontal from '../icons/EllipsisHorizontal.svelte';
	import Sparkles from '../icons/Sparkles.svelte';
	import Spark from '../icons/Spark.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import ArrowUturnLeft from '../icons/ArrowUturnLeft.svelte';
	import ArrowUturnRight from '../icons/ArrowUturnRight.svelte';
	import Sidebar from '../icons/Sidebar.svelte';

	export let id: null | string = null;
	let noteRoot: HTMLDivElement;
	let noteContent: HTMLDivElement;

	let editor = null;
	let revealedSearch = '';
	$: if (editor && note?.id === id && $pageUrl.searchParams.get('search')) {
		const query = $pageUrl.searchParams.get('search')!.trim().toLowerCase();
		const key = `${id}:${activePageId}:${query}`;
		if (query && revealedSearch !== key) {
			revealedSearch = key;
			tick().then(() => {
				if (!editor || note?.id !== id) return;
				let found = false;
				editor.state.doc.descendants((node, position) => {
					if (found || !node.isText) return;
					const text = (node.text ?? '').toLowerCase();
					const term = [query, ...query.split(/\s+/)].find((term) => text.includes(term));
					if (term) {
						const from = position + text.indexOf(term);
						editor.commands.setTextSelection({ from, to: from + term.length });
						editor.commands.scrollIntoView();
						found = true;
					}
				});
			});
		}
	}
	let autoFormat = true;
	$: noteFolder = note?.folder_id
		? ($folders as { id: string; name: string; meta?: { icon?: string | null } }[]).find(
				(folder) => folder.id === note.folder_id
			)
		: null;
	$: folderName = noteFolder?.name;
	let note = null;
	let activePageId = '';
	let activePage: NotePage;
	let savedCommentHashes: Record<string, string> = {};
	let pageBusy = false;
	let showNoteTabs = false;
	let noteTabsPreferenceReady = false;
	$: if (noteTabsPreferenceReady && !$mobile && $user?.id) {
		localStorage.setItem(`note-tabs-open:${$user.id}`, String(showNoteTabs));
	}
	const pendingFileUploads = new Set<Promise<any>>();
	let previousPage: NotePage | null = null;

	// Source mode edits the page's Markdown; the hidden editor follows it.
	let showSource = false;
	let sourceText = '';
	let sourceFileIds: string[] = [];
	let sourceShown = false;
	$: (id, activePageId, (showSource = false));
	$: if (showSource !== sourceShown) {
		sourceShown = showSource;
		if (showSource) {
			sourceText = activePage?.content?.md ?? '';
			sourceFileIds = activePage?.content?.json
				? contentFiles(activePage.content).map((file) => file.id)
				: (activePage?.content?.file_ids ?? []);
		}
	}
	const applySource = () =>
		editor?.commands.setContent(
			noteHtmlToDoc(editor.schema, noteMarkdownToHtml(sourceText), sourceFileIds)
		);
	let loadGeneration = 0;
	let pageScroll: Record<string, number> = {};
	$: activePage = note?.data?.pages?.find((p) => p.id === activePageId);
	$: activeDocumentId = activePage
		? `note:${note.id}:page:${activePage.id}:${activePage.generation}`
		: '';
	let presenceNoteId = '';
	let cursorTarget = null;
	let liveParticipants: {
		id: string;
		name: string;
		page_id?: string;
		document_id?: string;
		cursor?: any;
		cursor_position?: number;
	}[] = [];
	const clearPresence = () => (liveParticipants = []);
	$: if (presenceNoteId !== note?.id) {
		presenceNoteId = note?.id;
		clearPresence();
	}
	const presenceEventHandler = (event: { note_id: string; users: typeof liveParticipants }) => {
		if (!$socket?.connected || event.note_id !== note?.id) return;
		liveParticipants = event.users.filter((person) => person.id !== $user?.id);
	};
	const joinNote = () => {
		if (note?.id) $socket?.emit('note:join', { note_id: note.id });
	};
	const goToParticipant = async (person) => {
		const target = liveParticipants.find((participant) => participant.id === person.id);
		if (!target?.page_id || pageBusy) return;
		await selectPage(target.page_id);
		await tick();
		if (activePageId === target.page_id) cursorTarget = { ...target };
	};
	$: if (
		note?.id === id &&
		$pageUrl.searchParams.get('page') &&
		$pageUrl.searchParams.get('page') !== activePageId
	) {
		activatePage($pageUrl.searchParams.get('page'));
	}

	function activatePage(requested: string) {
		const target = note?.data?.pages?.find((p) => p.id === requested);
		if (!target || target.id === activePageId) return;
		const body = noteContent;
		if (body && activePageId) pageScroll[activePageId] = body.scrollTop;
		cursorTarget = null;
		activePageId = target.id;
		selectedContent = null;
		revealedSearch = '';
		localStorage.setItem(`note-page:${$user?.id}:${id}`, target.id);
		tick().then(() => {
			const container = noteContent;
			if (container) container.scrollTop = pageScroll[target.id] ?? 0;
			noteRoot
				?.querySelector(`[id="note-page-tab-${target.id}"]`)
				?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
		});
	}

	async function flushActivePage(leaving = false) {
		while (pendingFileUploads.size) await Promise.all([...pendingFileUploads]);
		if (note?.write_access && inputElement && (!leaving || editor?.isEditable))
			await inputElement.flush();
		if (debounceTimeout || titleInputFocused) {
			if (debounceTimeout) clearTimeout(debounceTimeout);
			debounceTimeout = null;
			await saveHandler(true);
		}
	}

	async function selectPage(pageId: string) {
		if (pageBusy || pageId === activePageId) return;
		const url = new URL($pageUrl);
		url.searchParams.set('page', pageId);
		try {
			pageBusy = true;
			await flushActivePage(true);
			await goto(url.pathname + url.search, { noScroll: true, keepFocus: true });
		} catch (error) {
			toast.error(String(error));
		} finally {
			pageBusy = false;
		}
	}

	// Links, embeds and tags. Titles come from the directory, so a renamed page shows its new name.
	const directory = createNoteDirectory();
	$: if (note) directory.set(note);

	/** Opens a target in a tab of the app, as Tasks and chat's note links do. */
	async function openInTab(target: NoteTarget) {
		const href = noteHref(target);
		await flushActivePage();
		if (appLayout?.openPageTab)
			appLayout.openPageTab({ href, label: directory.title(target, note?.id) || '' });
		else await goto(href);
	}

	/** A page of this note opens in place; another note, or Cmd/Ctrl-click, opens in a tab of the app. */
	async function openTarget(target: NoteTarget, event?: MouseEvent | KeyboardEvent) {
		if (target.noteId !== note?.id || (event && (event.metaKey || event.ctrlKey))) {
			await openInTab(target);
			return;
		}
		const pageId = target.pageId ?? note.data.pages[0].id;
		if (!note.data.pages.some((p) => p.id === pageId)) {
			toast.info($i18n.t('This page no longer exists'));
			return;
		}
		await selectPage(pageId);
		if (target.blockId) {
			await tick();
			revealBlock(target.blockId);
		}
	}

	function revealBlock(blockId: string) {
		const element = noteContent?.querySelector<HTMLElement>(`[data-id="${CSS.escape(blockId)}"]`);
		if (!element) return;
		element.scrollIntoView({ block: 'center' });
		if (editor) {
			const pos = editor.view.posAtDOM(element, 0);
			editor.commands.setTextSelection(pos);
		}
	}
	let revealedBlock = '';
	$: if (
		editor &&
		note?.id === id &&
		$pageUrl.hash &&
		revealedBlock !== `${activePageId}${$pageUrl.hash}`
	) {
		revealedBlock = `${activePageId}${$pageUrl.hash}`;
		tick().then(() => revealBlock(decodeString($pageUrl.hash.slice(1))));
	}

	let previewTarget: { target: NoteTarget; element: HTMLElement } | null = null;

	let graph: NoteGraph | null = null;
	let graphRequest: Promise<NoteGraph | null> | null = null;
	/** All readable pages and links, cached for the `[[` picker; `fresh` refetches it. */
	const loadGraph = (fresh = false) =>
		(graphRequest =
			(!fresh && graphRequest) ||
			getNoteGraph(getAccessToken())
				.then((result) => (graph = result))
				.catch(() => null));

	const titleMatches = (values: (string | null | undefined)[], query: string) =>
		values.some((value) => value?.toLowerCase().includes(query));

	/**
	 * Items for the `[[` picker, in Obsidian's syntax: `[[Note`, `/` for a page (as a path,
	 * since pages nest under a note like files in a folder), `#` for a heading, `#^` for a block,
	 * and `|alias` for the link text. `[[/` and `[[#` start from the open note and page.
	 */
	async function linkItems(query: string) {
		// Closing brackets typed by hand are part of the query until the link is made.
		const [rest, label = null] = query.replace(/\]+$/, '').split('|');
		const hash = rest.indexOf('#');
		const path = (hash === -1 ? rest : rest.slice(0, hash)).trim().toLowerCase();
		const anchor =
			hash === -1
				? null
				: rest
						.slice(hash + 1)
						.trim()
						.toLowerCase();

		// The open note from the editor, so new pages and renames show before the graph reloads.
		const current = {
			id: note.id,
			title: note.title,
			aliases: (note.meta?.properties?.aliases?.value ?? []) as string[],
			pages: note.data.pages.map((page) => ({
				id: page.id,
				title: pageTitle(note, page),
				parent_id: page.parent_id
			}))
		};
		const notes = [
			current,
			...((await loadGraph())?.notes ?? []).filter((other) => other.id !== note.id)
		];
		const names = (other: (typeof notes)[number]) =>
			[other.title || $i18n.t('Untitled'), ...(other.aliases ?? [])].map((name) =>
				name.toLowerCase()
			);

		if (!path.includes('/') && anchor === null)
			return notes
				.filter((other) => names(other).some((name) => name.includes(path)))
				.map((other) => ({
					target: { noteId: other.id, pageId: null },
					title: other.title || $i18n.t('Untitled'),
					detail: other.id === note.id ? $i18n.t('This note') : '',
					label
				}));

		// The note is the longest title the path starts with, so titles may contain "/" too.
		let target: (typeof notes)[number] | undefined = current;
		let pagePath: string | null = null;
		if (path.startsWith('/')) pagePath = path.slice(1);
		else if (path) {
			const matches = notes
				.flatMap((other) =>
					names(other)
						.filter((name) => path === name || path.startsWith(`${name}/`))
						.map((name) => ({ other, name }))
				)
				.sort((a, b) => b.name.length - a.name.length);
			target = matches[0]?.other;
			if (target && path !== matches[0].name) pagePath = path.slice(matches[0].name.length + 1);
		}
		if (!target) return [];
		const chosen = target;
		// Page paths as typed: "Parent/Child".
		const titles = new Map(
			chosen.pages.map((page, index) => [
				page.id,
				index === 0 ? chosen.title || $i18n.t('Untitled') : page.title
			])
		);
		const pathOf = (page: (typeof chosen.pages)[number]): string => {
			const parent = chosen.pages.find((p) => p.id === page.parent_id);
			return parent ? `${pathOf(parent)}/${titles.get(page.id)}` : titles.get(page.id)!;
		};
		const pages = chosen.pages.map((page) => ({
			id: page.id,
			title: titles.get(page.id)!,
			path: pathOf(page)
		}));

		if (anchor === null)
			return pages
				.filter((page) => page.path.toLowerCase().includes(pagePath ?? ''))
				.map((page) => ({
					target: { noteId: chosen.id, pageId: page.id },
					title: page.path,
					detail: chosen.title,
					label
				}));

		// `[[#` is the open page; `[[Note#` searches all the note's pages; `[[Note/Page#` one page.
		const scope =
			pagePath !== null
				? pages.filter((page) => page.path.toLowerCase() === pagePath)
				: path
					? pages
					: pages.filter((page) => page.id === activePageId);
		await directory.load(chosen.id);
		const loaded = directory.get(chosen.id);
		const blocks = anchor.startsWith('^');
		const search = blocks ? anchor.slice(1) : anchor;
		return scope.flatMap((page) =>
			pageBlocks(loaded?.data.pages.find((p) => p.id === page.id)?.content?.json)
				.filter((block) => (blocks ? block.type !== 'heading' : block.type === 'heading'))
				.filter((block) => block.text.toLowerCase().includes(search))
				.map((block) => ({
					target: { noteId: chosen.id, pageId: page.id, blockId: block.id },
					title: block.text,
					detail: blocks ? page.title : `H${block.level} · ${page.title}`,
					label
				}))
		);
	}

	let tagList: { id: string; name: string }[] | null = null;
	async function tagItems(query: string) {
		tagList ??= await getNoteTags(getAccessToken()).catch(() => []);
		const search = query.toLowerCase();
		return (tagList ?? [])
			.filter((tag) => tag.name.toLowerCase().includes(search) && tag.name.toLowerCase() !== search)
			.map((tag) => ({ title: `#${tag.name}`, name: tag.name }));
	}

	const noteExtensions = [
		...getNoteContentExtensions({
			directory,
			currentNoteId: () => note?.id ?? '',
			i18n,
			onOpen: openTarget,
			onPreview: (target, element) => (previewTarget = { target, element })
		}),
		NoteLinkSuggestion.configure({
			render: getSuggestionRenderer(SuggestionList, { i18n, load: linkItems })
		}),
		Hashtag.configure({
			onOpen: async (tag) => {
				await flushActivePage();
				await goto(`/notes?query=${encodeURIComponent(`tag:${tag}`)}`);
			},
			render: getSuggestionRenderer(SuggestionList, { i18n, load: tagItems })
		})
	];

	// The Pages panel also shows the open page's outline, links and local graph.
	let panelView: 'pages' | 'outline' | 'links' = 'pages';
	let showPalette = false;
	let paletteMode: 'switch' | 'commands' = 'switch';
	let showHistory = false;
	let propertiesElement: NoteProperties;

	/** Saves changed properties; the server merges them by name. */
	async function saveProperties(changes: Record<string, NoteProperty | null>) {
		const merged = { ...(note.meta?.properties ?? {}), ...changes };
		note.meta = {
			...(note.meta ?? {}),
			properties: Object.fromEntries(Object.entries(merged).filter(([, value]) => value !== null))
		};
		await updateNoteById(getAccessToken(), id, { meta: { properties: changes } }).catch((error) =>
			toast.error(String(error))
		);
	}

	async function addProperty() {
		if (activePageId !== note.data.pages[0].id) await selectPage(note.data.pages[0].id);
		await tick();
		propertiesElement?.add();
	}

	function openSidePanel(view: typeof panelView) {
		panelView = view;
		showNoteTabs = true;
	}

	/** A new page with editor content, beside the open one; returns its id. */
	async function createPageWithContent(title: string, json: any) {
		const pageId = await pageAction(
			{ action: 'create', title, parent_id: activePage?.parent_id ?? null },
			{ stay: true }
		);
		if (!pageId || pageId === activePageId) return null;
		await savePageContent(pageId, json);
		return pageId;
	}

	async function savePageContent(pageId: string, json: any) {
		const doc = PMNode.fromJSON(editor.schema, json);
		const container = document.createElement('div');
		container.append(DOMSerializer.fromSchema(editor.schema).serializeFragment(doc.content));
		const html = container.innerHTML;
		const saved = await updateNoteById(getAccessToken(), id, {
			data: { content: { json, html, md: inputElement.htmlToMarkdown(html) } },
			page_id: pageId
		});
		if (saved) mergePages(saved.data.pages, saved.data.pages_revision);
	}

	/** Obsidian's "Extract current selection": the selection becomes a new page and a link to it. */
	async function extractSelection() {
		if (!editor || editor.state.selection.empty || !note.write_access) return;
		const { from, to } = editor.state.selection;
		const slice = editor.state.doc.slice(from, to);
		const blocks = slice.content.firstChild?.isInline
			? [editor.schema.nodes.paragraph.create(null, slice.content).toJSON()]
			: slice.content.toJSON();
		const title =
			editor.state.doc.textBetween(from, to, '\n').trim().split('\n')[0] || $i18n.t('Untitled');
		try {
			const pageId = await createPageWithContent(title, { type: 'doc', content: blocks });
			if (pageId)
				editor
					.chain()
					.focus()
					.insertContentAt(
						{ from, to },
						{ type: 'noteLink', attrs: { noteId: note.id, pageId, title } }
					)
					.run();
		} catch (error) {
			toast.error(String(error));
		}
	}

	/** Obsidian's "Merge current file with another": this page goes to the end of the target, then is deleted. */
	async function mergeInto(targetId: string) {
		const target = note.data.pages.find((p) => p.id === targetId);
		if (!target || !editor || !note.write_access) return;
		try {
			await flushActivePage();
			let targetJson = target.content.json;
			if (!targetJson) {
				// A page written as Markdown elsewhere has no editor JSON yet: parse it like the editor would.
				targetJson = noteHtmlToDoc(
					editor.schema,
					target.content.html || noteMarkdownToHtml(target.content.md ?? ''),
					target.content.file_ids
				).toJSON();
			}
			const json = {
				type: 'doc',
				content: [...(targetJson.content ?? []), ...(editor.getJSON().content ?? [])]
			};
			await savePageContent(targetId, json);
			await pageAction({ action: 'delete', page_id: activePageId });
			await selectPage(targetId);
		} catch (error) {
			toast.error(String(error));
		}
	}

	$: paletteCommands = note
		? ([
				{ id: 'switch', title: $i18n.t('Open page...'), run: () => openPalette('switch') },
				{ id: 'outline', title: $i18n.t('Show outline'), run: () => openSidePanel('outline') },
				{ id: 'links', title: $i18n.t('Show backlinks'), run: () => openSidePanel('links') },
				{ id: 'history', title: $i18n.t('Show version history'), run: () => (showHistory = true) },
				{
					id: 'copy-link',
					title: $i18n.t('Copy link to page'),
					run: async () => {
						await copyToClipboard(
							`${window.location.origin}${noteHref({ noteId: note.id, pageId: activePageId })}`
						);
						toast.success($i18n.t('Copied link to clipboard'));
					}
				},
				...(note.write_access
					? [
							{ id: 'property', title: $i18n.t('Add property'), run: addProperty },
							{
								id: 'extract',
								title: $i18n.t('Extract selection to new page'),
								run: extractSelection
							},
							{
								id: 'callout',
								title: $i18n.t('Insert callout'),
								run: () => editor?.chain().focus().wrapIn('callout').run()
							},
							{
								id: 'math',
								title: $i18n.t('Insert math block'),
								run: () => editor?.chain().focus().insertContent({ type: 'mathBlock' }).run()
							},
							{
								id: 'footnote',
								title: $i18n.t('Insert footnote'),
								run: () => {
									let count = 0;
									editor?.state.doc.descendants((node) => {
										if (node.type.name === 'footnoteDefinition') count++;
									});
									const label = String(count + 1);
									editor
										?.chain()
										.focus()
										.insertContent({ type: 'footnoteReference', attrs: { label } })
										.insertContentAt(editor.state.doc.content.size, {
											type: 'footnoteDefinition',
											attrs: { label }
										})
										.run();
								}
							},
							...note.data.pages
								.filter((page) => page.id !== activePageId)
								.map((page) => ({
									id: `merge:${page.id}`,
									title: $i18n.t('Merge this page into: {{title}}', {
										title: pageTitle(note, page)
									}),
									run: () => mergeInto(page.id)
								}))
						]
					: [])
			] as NoteCommand[])
		: [];

	function openPalette(mode: 'switch' | 'commands') {
		paletteMode = mode;
		showPalette = true;
	}

	const paletteShortcut = (event: KeyboardEvent) => {
		if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
		const key = event.key.toLowerCase();
		if (key !== 'o' && key !== 'p') return;
		if (!noteRoot?.isConnected || noteRoot.offsetParent === null) return;
		event.preventDefault();
		openPalette(key === 'o' ? 'switch' : 'commands');
	};

	/** Applies a page operation and opens the resulting page, unless `stay` keeps the current one. */
	async function pageAction(
		operation: Omit<NotePageOperation, 'revision'>,
		{ stay = false } = {}
	): Promise<string | null> {
		if (pageBusy) return null;
		pageBusy = true;
		try {
			if (
				['create', 'duplicate'].includes(operation.action) ||
				(operation.action === 'delete' && operation.page_id === activePageId)
			) {
				await flushActivePage();
			}
			const previous = note.data.pages;
			const activeIndex = previous.findIndex((p) => p.id === activePageId);
			const newId = ['create', 'duplicate'].includes(operation.action) ? uuidv4() : undefined;
			const saved = await updateNotePages(getAccessToken(), id, {
				...operation,
				new_id: newId,
				revision: note.data.pages_revision
			});
			mergePages(saved.data.pages, saved.data.pages_revision);
			if (stay && saved.data.pages.some((p) => p.id === activePageId)) return newId ?? activePageId;
			const target =
				newId ??
				(saved.data.pages.some((p) => p.id === activePageId)
					? activePageId
					: saved.data.pages[Math.min(activeIndex, saved.data.pages.length - 1)].id);
			activatePage(target);
			const url = new URL($pageUrl);
			url.searchParams.set('page', target);
			// The old page was flushed above; the new editor is still initializing.
			await goto(url.pathname + url.search, {
				replaceState: true,
				noScroll: true,
				keepFocus: true
			});
			return newId ?? target;
		} catch (error) {
			toast.error(String(error));
			const current = await getNoteById(getAccessToken(), id).catch(() => null);
			if (current) mergePages(current.data.pages, current.data.pages_revision);
			return null;
		} finally {
			pageBusy = false;
		}
	}

	function mergePages(incoming: NotePage[], revision: number) {
		if (!incoming || revision < (note.data.pages_revision ?? 0)) return;
		const previous = note.data.pages;
		const oldIndex = previous.findIndex((p) => p.id === activePageId);
		const oldPage = previous[oldIndex];
		const nextPage = incoming.find((p) => p.id === activePageId);
		if (
			!pageBusy &&
			note.write_access &&
			oldPage?.content?.md &&
			(!nextPage ||
				(nextPage.generation > oldPage.generation && nextPage.content.md !== oldPage.content.md))
		) {
			previousPage = structuredClone(oldPage);
		}
		note.data.pages = incoming.map((remote) => {
			savedCommentHashes[remote.id] = contentHash(noteCommentText(remote.content));
			const local = previous.find((p) => p.id === remote.id);
			if (local && local.generation > remote.generation)
				return {
					...local,
					title: remote.title,
					inherit_note_title: remote.inherit_note_title,
					parent_id: remote.parent_id
				};
			if (local && local.generation === remote.generation) {
				if (local.revision > remote.revision)
					return {
						...local,
						title: remote.title,
						inherit_note_title: remote.inherit_note_title,
						parent_id: remote.parent_id
					};
				if (remote.id === activePageId && note.write_access)
					return { ...remote, content: local.content };
			}
			return remote;
		});
		note.data.pages_revision = revision;
		if (!note.data.pages.some((p) => p.id === activePageId)) {
			activatePage(note.data.pages[Math.max(0, Math.min(oldIndex, note.data.pages.length - 1))].id);
			const url = new URL($pageUrl);
			url.searchParams.set('page', activePageId);
			void goto(url, { replaceState: true, noScroll: true, keepFocus: true });
		}
	}

	const hasPublicReadGrant = (grants) =>
		Array.isArray(grants) &&
		grants.some(
			(grant) =>
				grant?.principal_type === 'user' &&
				grant?.principal_id === '*' &&
				grant?.permission === 'read'
		);

	let wordCount = 0;
	let charCount = 0;

	$: if (editor) {
		wordCount = editor.storage.characterCount.words();
		charCount = editor.storage.characterCount.characters();
	}

	let selectedModelId = null;

	$: commentsEnabled = !!($config?.features?.enable_comments && $user && note?.id);
	let currentNoteComments: CommentsRequest | null = null;
	let linkedComment = '';
	$: if (commentsEnabled && note?.id === id && $pageUrl.href !== linkedComment) {
		linkedComment = $pageUrl.href;
		const comment_id = $pageUrl.searchParams.get('comment');
		if (comment_id)
			currentNoteComments = { resource_type: 'note', resource_id: note.id, comment_id };
	}
	$: if (currentNoteComments && (!commentsEnabled || currentNoteComments.resource_id !== note?.id))
		currentNoteComments = null;
	// Editable notes comment from the formatting toolbar instead of the floating selection button.
	$: selectionCommentsEnabled = commentsEnabled && !!note?.write_access;
	const commentOnSelection = async () => {
		const selected = selectedComment();
		if (!selected) {
			currentNoteComments = { resource_type: 'note', resource_id: note.id };
			return;
		}
		try {
			await selected.options.prepare?.();
		} catch (e) {
			toast.error(e instanceof Error ? e.message : String(e));
			return;
		}
		commentSelectionDraft.set(selected);
		window.getSelection()?.removeAllRanges();
	};
	let noteChatId = null;
	let noteChatExpanded = false;
	let noteChatExpandButtonElement: HTMLButtonElement;
	let noteChatMessageInput = null;
	// Folded to a pill until hovered or used; a draft or open conversation keeps it out.
	let noteChatPrompt = '';
	let noteChatHovered = false;
	let noteChatEngaged = false;
	$: noteChatOpen =
		noteChatExpanded || noteChatHovered || noteChatEngaged || noteChatPrompt.trim() !== '';
	// The chat composer records audio; in a note chat it lands in the note instead of the message.
	$: noteAudioHandler = note?.write_access ? (file: File) => inputFileHandler(file) : null;
	const insertToNote = (content: string) => {
		if (!editor || editor.isDestroyed) return;
		if (showSource) {
			const base = sourceText.replace(/\n+$/, '');
			sourceText = base ? `${base}\n\n${content}` : content;
			applySource();
			return;
		}
		editor.commands.insertContent(noteMarkdownToHtml(content));
		inputElement?.focus();
	};
	// Opening a note lands in its body; the docked chat composer no longer takes focus.
	let focusedNoteId = '';
	const focusOpenedNote = (instance) => {
		if (!instance || instance.isDestroyed || !note?.id || note.id === focusedNoteId) return;
		if (!instance.isEditable) return;
		focusedNoteId = note.id;
		if (note.write_access && !$mobile && document.activeElement === document.body)
			instance.view.focus();
	};
	let noteChatNoteId = '';
	let noteChatLoading = false;
	let noteChats = [];
	let noteChatDraftKey = '';
	let noteChatCreating = false;

	let selectedContent = null;
	let noteAttachmentFiles = [];
	let noteChatSuggestedPrompts = [];
	$: noteAttachmentFiles = contentFiles(activePage?.content);
	$: noteChatSuggestedPrompts = [
		$i18n.t('Enhance this note and update it.'),
		$i18n.t('Summarize this note.'),
		$i18n.t('Extract action items from this note.'),
		$i18n.t('Rewrite the selected text.')
	];

	let showDeleteConfirm = false;
	let showAccessControlModal = false;
	let savedAccessGrants = [];

	let ignoreBlur = false;
	let titleInputFocused = false;
	let titleGenerating = false;
	let titleInputElement: HTMLInputElement;
	let pagesToggleElement: HTMLButtonElement;

	let dragged = false;
	let loading = false;

	let inputElement = null;

	// Computed HTML for editor: fall back to markdown if HTML is missing
	$: editorHtml =
		activePage?.content?.html ||
		(activePage?.content?.md ? noteMarkdownToHtml(activePage.content.md) : '');

	const init = async () => {
		const generation = ++loadGeneration;
		const noteId = id;
		autoFormat = true;
		loading = true;
		const res = await getNoteById(getAccessToken(), id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (generation !== loadGeneration || id !== noteId) return;
		if (res) {
			if (note?.id && note.id !== res.id) $socket?.emit('note:leave', { note_id: note.id });
			previousPage = null;
			note = res;
			savedCommentHashes = Object.fromEntries(
				res.data.pages.map((p: NotePage) => [p.id, contentHash(noteCommentText(p.content))])
			);
			const requested = $pageUrl.searchParams.get('page');
			const remembered = localStorage.getItem(`note-page:${$user?.id}:${id}`);
			activePageId = '';
			activatePage(
				note.data.pages.find((p) => p.id === (requested || remembered))?.id ?? note.data.pages[0].id
			);
			if (requested && requested !== activePageId)
				toast.info($i18n.t('This page no longer exists'));
			if (!Array.isArray(note?.access_grants)) {
				note.access_grants = [];
			}

			$socket?.off('events', noteEventHandler);
			$socket?.on('events', noteEventHandler);
			$socket?.off('disconnect', clearPresence);
			$socket?.on('disconnect', clearPresence);
			$socket?.off('connect', joinNote);
			$socket?.on('connect', joinNote);
			joinNote();
		} else {
			goto('/');
			return;
		}

		loading = false;
	};

	const moveHandler = async (folderId: string | null) => {
		const previous = note.folder_id;
		const res = await updateNoteFolderIdById(getAccessToken(), id, folderId).catch((e) => {
			toast.error(`${e}`);
			return null;
		});
		if (!res) return;

		note.folder_id = folderId;
		toast.success($i18n.t('Note moved successfully'));
		for (const moved of [previous, folderId]) if (moved) void refreshFolderChatLists(moved);
	};

	let debounceTimeout: NodeJS.Timeout | null = null;

	const saveHandler = async (propagateError = false) => {
		if (!note) return;
		const res = await updateNoteById(getAccessToken(), id, {
			title: note?.title === '' ? $i18n.t('Untitled') : note.title
		}).catch((e) => {
			toast.error(`${e}`);
			if (propagateError) throw e;
		});

		if (res) {
			await refreshPins(getAccessToken());
		}
	};

	const changeDebounceHandler = () => {
		if (debounceTimeout) {
			clearTimeout(debounceTimeout);
		}

		debounceTimeout = setTimeout(() => {
			debounceTimeout = null;
			saveHandler();
		}, 200);
	};

	const flushBeforeLeave = async () => {
		if (!note || !inputElement || loading || pageBusy) return;
		try {
			await flushActivePage(true);
		} catch (error) {
			toast.error(String(error));
			throw error;
		}
	};
	onNavigate(flushBeforeLeave);
	onTabLeave(flushBeforeLeave);
	onTabAttach(flushBeforeLeave);

	$: if (id) {
		init();
	}

	const generateTitleHandler = async () => {
		const content = note.data.pages.map((p) => `${p.title}\n${p.content.md}`).join('\n\n');
		const DEFAULT_TITLE_GENERATION_PROMPT_TEMPLATE = `### Task:
Generate a concise title summarizing the content in the content's primary language.
### Guidelines:
- The title should clearly represent the main theme or subject of the content.
- Keep it short: 2-4 words is best.
- Do not use emojis, quotation marks, or special formatting.
- Write the title in the content's primary language.
- Prioritize accuracy over creativity.
- Your entire response must consist solely of the JSON object, without any introductory or concluding text.
- The output must be a single, raw JSON object, without any markdown code fences or other encapsulating text.
- Ensure no conversational text, affirmations, or explanations precede or follow the raw JSON output, as this will cause direct parsing failure.
### Output:
JSON format: { "title": "your concise title here" }
### Examples:
- { "title": "Stock Trends" },
- { "title": "Chocolate Chip Cookies" },
- { "title": "Music Streaming" },
- { "title": "Remote Work" }
### Content:
<content>
${content}
</content>`;

		const oldTitle = JSON.parse(JSON.stringify(note.title));
		note.title = '';
		titleGenerating = true;

		const res = await generateOpenAIChatCompletion(
			getAccessToken(),
			{
				model: selectedModelId,
				stream: false,
				messages: [
					{
						role: 'user',
						content: DEFAULT_TITLE_GENERATION_PROMPT_TEMPLATE
					}
				]
			},
			`${WEBUI_BASE_URL}/api`
		);
		if (res) {
			// Step 1: Safely extract the response string
			const response = res?.choices[0]?.message?.content ?? '';

			try {
				const jsonStartIndex = response.indexOf('{');
				const jsonEndIndex = response.lastIndexOf('}');

				if (jsonStartIndex !== -1 && jsonEndIndex !== -1) {
					const jsonResponse = response.substring(jsonStartIndex, jsonEndIndex + 1);
					const parsed = JSON.parse(jsonResponse);

					if (parsed && parsed.title) {
						note.title = parsed.title.trim();
					}
				}
			} catch (e) {
				console.error('Error parsing JSON response:', e);
				toast.error($i18n.t('Failed to generate title'));
			}
		}

		if (!note.title) {
			note.title = oldTitle;
		}

		titleGenerating = false;
		await tick();
		if (!$mobile && document.activeElement === document.body) titleInputElement?.focus();
		changeDebounceHandler();
	};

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

	const inputFileHandler = (
		file,
		uploadEditor = editor,
		pos = uploadEditor?.state.selection.from
	) => {
		if (!uploadEditor || uploadEditor.isDestroyed || !file) return Promise.resolve(null);
		const id = uuidv4();
		// Keep upload UI local so unfinished files never enter saved or shared content.
		uploadEditor.view.dispatch(
			uploadEditor.state.tr.setMeta(fileUploadsKey, { add: { id, pos, file } })
		);
		const pending = (async () => {
			try {
				const item = await processInputFile(file);
				if (!item || uploadEditor.isDestroyed) return null;
				const placeholder = fileUploadsKey
					.getState(uploadEditor.state)
					?.find(undefined, undefined, (spec) => spec.id === id)[0];
				if (!placeholder) return null;
				uploadEditor
					.chain()
					.setMeta(fileUploadsKey, { remove: id })
					.insertContentAt(
						placeholder.from,
						item.type === 'image'
							? { type: 'image', attrs: { src: item.url } }
							: { type: 'fileAttachment', attrs: { id: item.id, name: item.name, size: item.size } }
					)
					.focus()
					.run();
				return item;
			} catch (error) {
				toast.error(String(error));
				return null;
			} finally {
				if (!uploadEditor.isDestroyed) {
					uploadEditor.view.dispatch(uploadEditor.state.tr.setMeta(fileUploadsKey, { remove: id }));
				}
			}
		})();
		pendingFileUploads.add(pending);
		pending.finally(() => pendingFileUploads.delete(pending));
		return pending;
	};

	const processInputFile = async (file) => {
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

		if (file['type'].startsWith('image/') || isHeicImage(file)) {
			const imageFile = isHeicImage(file) ? await convertHeicToJpeg(file).catch(() => null) : file;
			if (!imageFile) throw new Error($i18n.t('Failed to read file'));

			const uploadImagePromise = new Promise(async (resolve, reject) => {
				let reader = new FileReader();
				reader.onload = async (event) => {
					try {
						let imageUrl = event.target.result;
						imageUrl = await compressImageHandler(imageUrl, $settings, $config);

						const fileId = uuidv4();
						const fileItem = {
							id: fileId,
							type: 'image',
							url: `${imageUrl}`
						};
						resolve(fileItem);
					} catch (err) {
						reject(err);
					}
				};

				reader.readAsDataURL(imageFile);
			});

			return await uploadImagePromise;
		} else {
			if (!file.size) throw new Error($i18n.t('You cannot upload an empty file.'));
			const metadata =
				(file.type.startsWith('audio/') || file.type.startsWith('video/')) &&
				$settings?.audio?.stt?.language
					? { language: $settings.audio.stt.language }
					: null;
			// Save the attachment as soon as it is uploaded; transcription runs on the server.
			const uploaded = await uploadFile(getAccessToken(), file, metadata, null, false);
			if (!uploaded?.id) return null;
			if (uploaded.error) toast.warning(uploaded.error);
			return { type: 'file', id: uploaded.id, name: file.name, size: file.size };
		}
	};

	const inputFilesHandler = async (
		inputFiles,
		uploadEditor = editor,
		position = uploadEditor?.state.selection.from
	) => {
		for (const file of inputFiles) {
			await inputFileHandler(file, uploadEditor, position);
			position = uploadEditor?.state.selection.to;
		}
	};

	const uploadNoteFilesHandler = () => {
		const input = document.createElement('input');
		input.type = 'file';
		input.multiple = true;
		const uploadEditor = editor;
		const position = uploadEditor?.state.selection.from;
		input.onchange = () => inputFilesHandler(Array.from(input.files ?? []), uploadEditor, position);
		input.click();
	};

	// The docked composer is always mounted, so list existing chats without creating one;
	// an empty note gets a draft whose backing chat is created on the first message.
	const loadNoteChat = async (noteId: string) => {
		noteChatId = null;
		noteChats = [];
		noteChatDraftKey = '';
		noteChatExpanded = false;
		noteChatEngaged = false;
		noteChatLoading = true;
		const chats = await getNoteChatsById(getAccessToken(), noteId).catch((error) => {
			console.error('[note-chat] history failed', { noteId, error });
			return [];
		});
		if (noteId !== noteChatNoteId) return;
		noteChatLoading = false;
		noteChats = chats ?? [];
		if (noteChats.length > 0) noteChatId = noteChats[0].id;
		else noteChatDraftKey = `${Date.now()}`;
	};
	$: if (note?.id && note.id !== noteChatNoteId) {
		noteChatNoteId = note.id;
		loadNoteChat(note.id);
	}

	const createNoteChat = async () => {
		if (!note?.id || noteChatLoading) return;

		noteChatId = null;
		noteChatDraftKey = `${Date.now()}`;
		noteChatExpanded = true;
	};

	const createNoteChatOnFirstMessage = async () => {
		if (!note?.id || noteChatCreating) return null;

		noteChatCreating = true;
		try {
			const chat = await createNoteChatById(getAccessToken(), note.id).catch((error) => {
				console.error('[note-chat] create failed', { noteId: note?.id, error });
				toast.error(`${error}`);
				return null;
			});
			const chats = chat
				? await getNoteChatsById(getAccessToken(), note.id).catch((error) => {
						console.error('[note-chat] history failed', { noteId: note?.id, error });
						return null;
					})
				: null;

			if (chat?.id) {
				noteChats = chats ?? [chat, ...noteChats.filter((item) => item.id !== chat.id)];
			}

			return chat;
		} finally {
			noteChatCreating = false;
		}
	};

	const deleteNoteChat = async (chatId) => {
		if (!note?.id || !chatId) return;

		const deleted = await deleteChatById(getAccessToken(), chatId).catch((error) => {
			console.error('[note-chat] delete failed', { noteId: note?.id, chatId, error });
			toast.error(`${error}`);
			return null;
		});

		if (!deleted) return;
		updateFolderChatLists({ id: chatId }, undefined, true);
		closeChatTabs(chatId);

		let chats =
			(await getNoteChatsById(getAccessToken(), note.id).catch((error) => {
				console.error('[note-chat] history failed', { noteId: note?.id, error });
				return null;
			})) ?? [];

		if (noteChatId === chatId) {
			noteChatId = chats[0]?.id ?? null;
			if (!noteChatId) noteChatDraftKey = `${Date.now()}`;
		}

		noteChats = chats;
	};

	const downloadHandler = async (type, pageId: string | null = null) => {
		try {
			await flushActivePage();
			const saved = await getNoteById(getAccessToken(), id);
			await downloadNote(saved, type, pageId);
		} catch (error) {
			toast.error(String(error));
		}
	};

	const deleteNoteHandler = async (id) => {
		const res = await deleteNoteById(getAccessToken(), id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			if (debounceTimeout) clearTimeout(debounceTimeout);
			debounceTimeout = null;
			$socket?.emit('note:leave', { note_id: id });
			note = null;
			await refreshPins(getAccessToken());
			toast.success($i18n.t('Note deleted successfully'));
			goto('/library/notes');
		} else {
			toast.error($i18n.t('Failed to delete note'));
		}
	};

	const onDragOver = (e) => {
		e.preventDefault();

		if (
			e.dataTransfer?.types?.includes('text/plain') ||
			e.dataTransfer?.types?.includes('text/html')
		) {
			dragged = false;
			return;
		}

		// Check if the dragged item is a file or image
		if (e.dataTransfer?.types?.includes('Files') && e.dataTransfer?.items) {
			const items = Array.from(e.dataTransfer.items);
			const hasFiles = items.some((item) => item.kind === 'file');
			const hasImages = items.some((item) => item.type.startsWith('image/'));

			if (hasFiles && !hasImages) {
				dragged = true;
			} else {
				dragged = false;
			}
		} else {
			dragged = false;
		}
	};

	const onDragLeave = () => {
		dragged = false;
	};

	const onDrop = async (e) => {
		e.preventDefault();
		console.log(e);

		if (e.dataTransfer?.files) {
			const inputFiles = Array.from(e.dataTransfer?.files);
			if (inputFiles && inputFiles.length > 0) {
				console.log(inputFiles);
				inputFilesHandler(inputFiles);
			}
		}

		dragged = false;
	};

	const noteEventHandler = async (event) => {
		const { type, data } = event?.data ?? {};
		if (!data) return;
		if (type === 'note:presence') {
			presenceEventHandler(data);
			return;
		}
		if (type !== 'note:updated') return;
		const _note = data;
		if (_note.id !== id || !note) return;
		if (_note.page) {
			const remote = _note.page;
			const local = note.data.pages.find((p) => p.id === remote.id);
			if (!local || remote.revision < local.revision || remote.generation < local.generation)
				return;
			savedCommentHashes[remote.id] = contentHash(noteCommentText(remote.content));
			if (
				remote.id === activePageId &&
				note.write_access &&
				remote.generation === local.generation
			) {
				local.revision = remote.revision;
			} else {
				note.data.pages = note.data.pages.map((p) => (p.id === remote.id ? remote : p));
				if (remote.id === activePageId && !note.write_access)
					editor?.commands.setContent(
						remote.content.json ||
							noteHtmlToDoc(
								editor.schema,
								remote.content.html || noteMarkdownToHtml(remote.content.md),
								remote.content.file_ids
							)
					);
			}
			return;
		}
		if (_note.data?.pages) mergePages(_note.data.pages, _note.data.pages_revision);
		if (_note.access_grants) note.access_grants = _note.access_grants;
		if (_note.meta) note.meta = _note.meta;
		if (_note.title && !titleInputFocused && !debounceTimeout) note.title = _note.title;

		if (_note.updated_at) note.updated_at = _note.updated_at;
	};

	onMount(async () => {
		document.addEventListener('keydown', paletteShortcut);
		showNoteTabs = !$mobile && localStorage.getItem(`note-tabs-open:${$user?.id}`) === 'true';
		noteTabsPreferenceReady = true;
		await tick();

		selectedModelId =
			resolveDefaultModelIds(
				$baseModels,
				$settings?.models,
				$config?.default_models?.split(','),
				$config?.fallback_default_models?.split(',')
			)[0] ?? '';

		const dropzoneElement = document.getElementById('note-editor');

		// dropzoneElement?.addEventListener('dragover', onDragOver);
		// dropzoneElement?.addEventListener('drop', onDrop);
		// dropzoneElement?.addEventListener('dragleave', onDragLeave);
	});

	onDestroy(() => {
		document.removeEventListener('keydown', paletteShortcut);
		loadGeneration++;
		if (note?.id) $socket?.emit('note:leave', { note_id: note.id });
		if (debounceTimeout) clearTimeout(debounceTimeout);
		$socket?.off('events', noteEventHandler);
		$socket?.off('disconnect', clearPresence);
		$socket?.off('connect', joinNote);

		const dropzoneElement = document.getElementById('note-editor');

		if (dropzoneElement) {
			// dropzoneElement?.removeEventListener('dragover', onDragOver);
			// dropzoneElement?.removeEventListener('drop', onDrop);
			// dropzoneElement?.removeEventListener('dragleave', onDragLeave);
		}
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle
	title={note?.title
		? `${note?.title.length > 30 ? `${note?.title.slice(0, 30)}...` : note?.title} / ${$WEBUI_NAME}`
		: `${$WEBUI_NAME}`}
/>

{#if note && activePage}
	<AccessControlModal
		bind:show={showAccessControlModal}
		bind:accessGrants={note.access_grants}
		accessRoles={['read', 'write']}
		share={$user?.permissions?.sharing?.notes || $user?.role === 'admin'}
		sharePublic={$user?.permissions?.sharing?.public_notes || $user?.role === 'admin'}
		shareUsers={($user?.permissions?.access_grants?.allow_users ?? true) || $user?.role === 'admin'}
		allowGroups={($user?.permissions?.access_grants?.allow_groups ?? true) ||
			$user?.role === 'admin'}
		onChange={async () => {
			if (id) {
				try {
					const saved = await updateNoteAccessGrants(
						getAccessToken(),
						id,
						note.access_grants ?? []
					);
					savedAccessGrants = structuredClone(saved.access_grants);
					toast.success($i18n.t('Saved'));
				} catch (error) {
					note.access_grants = structuredClone(savedAccessGrants);
					toast.error(`${error}`);
				}
			}
		}}
	/>
{/if}

<FilesOverlay show={dragged} />

{#if note}
	<NotePalette
		bind:show={showPalette}
		mode={paletteMode}
		commands={paletteCommands}
		{loadGraph}
		onOpen={openTarget}
	/>
	{#if activePage}
		<NoteHistory
			bind:show={showHistory}
			noteId={note.id}
			pageId={activePageId}
			pageTitle={pageTitle(note, activePage)}
			editable={note.write_access}
			extensions={noteExtensions}
			beforeRestore={flushActivePage}
		/>
	{/if}
{/if}
{#if previewTarget}
	{#key previewTarget}
		<NoteLinkPreview
			{directory}
			target={previewTarget.target}
			anchor={previewTarget.element}
			onClose={() => (previewTarget = null)}
		/>
	{/key}
{/if}

<DeleteConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete note?')}
	on:confirm={() => {
		deleteNoteHandler(note.id);
		showDeleteConfirm = false;
	}}
>
	<div class=" text-sm text-base-500">
		{$i18n.t('This will delete')} <span class="  font-normal">{note?.title}</span>.
	</div>
</DeleteConfirmDialog>

<svelte:window
	on:pointerdown={(event) => {
		if (noteContent?.contains(event.target as Node)) noteChatEngaged = false;
	}}
/>

<div bind:this={noteRoot} class="w-full h-full flex">
	<div class="h-full flex flex-col min-w-0 flex-1 relative">
		<div class="relative flex-1 w-full h-full flex justify-center" id="note-editor">
			{#if loading}
				<div class=" absolute top-0 bottom-0 start-0 end-0 flex">
					<div class="m-auto">
						<Spinner className="size-5" />
					</div>
				</div>
			{:else if note && activePage}
				<div class=" w-full flex flex-col {loading ? 'opacity-20' : ''}">
					<div class="shrink-0 w-full flex justify-between items-center px-1.5 md:px-3">
						<div class="w-full min-w-0 flex items-center">
							{#if $mobile && !pageTab}
								<Tooltip
									content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
								>
									<button
										id="sidebar-toggle-button"
										class=" cursor-pointer flex rounded-lg hover:bg-base-100 dark:hover:bg-base-850 transition cursor-"
										aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
										type="button"
										on:click={() => {
											showSidebar.set(!$showSidebar);
										}}
									>
										<div class=" self-center p-1.5">
											<Sidebar className="size-4" />
										</div>
									</button>
								</Tooltip>
							{/if}

							{#if folderName}
								<!-- A note in a folder shows its folder as the folder's tab title does, then › and the title. -->
								<a
									href={`/folders/${note.folder_id}`}
									class="ms-1.5 flex max-w-48 shrink-0 items-center gap-1.5 text-sm md:ms-0.5 text-base-400 transition-colors hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
									on:click|preventDefault={() => goto(`/folders/${note.folder_id}`)}
								>
									<!-- The folder tab's icon: its emoji, or the folder glyph. -->
									{#if noteFolder?.meta?.icon}
										<Emoji shortCode={noteFolder.meta.icon} className="size-3.5" />
									{:else}
										<FolderIcon className="size-3.5 shrink-0" strokeWidth="2" />
									{/if}
									<span class="truncate">{folderName}</span>
								</a>
								<ChevronRight
									className="mx-1 size-3.5 shrink-0 text-base-400 rtl:rotate-180 dark:text-base-500"
									strokeWidth="2"
								/>
							{:else}
								<Tooltip content={$i18n.t('Back')} className="flex shrink-0 ms-px md:-ms-1">
									<button
										class="flex h-6 {($settings?.highContrastMode ?? false)
											? 'w-6'
											: 'w-4'} items-center justify-center rounded-md text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
										aria-label={$i18n.t('Back')}
										type="button"
										on:click={() => goto('/library/notes')}
									>
										<ChevronLeft className="size-3" strokeWidth="2" />
									</button>
								</Tooltip>
							{/if}

							<input
								class="w-full min-w-0 ms-0.5 text-sm font-normal bg-transparent outline-hidden"
								type="text"
								bind:this={titleInputElement}
								bind:value={note.title}
								placeholder={titleGenerating ? $i18n.t('Generating...') : $i18n.t('Title')}
								aria-label={$i18n.t('Title')}
								disabled={(note?.user_id !== $user?.id && $user?.role !== 'admin') ||
									titleGenerating}
								required
								on:focus={() => {
									titleInputFocused = true;
								}}
								on:blur={(e) => {
									// check if target is generate button
									if (ignoreBlur) {
										ignoreBlur = false;
										return;
									}

									if (
										e.relatedTarget instanceof HTMLElement &&
										e.relatedTarget.id === 'generate-title-button'
									) {
										return;
									}

									titleInputFocused = false;
									changeDebounceHandler();
								}}
							/>

							{#if titleInputFocused && !titleGenerating}
								<div
									class="flex self-center items-center space-x-1.5 z-10 translate-y-[0.5px] -translate-x-[0.5px] ps-2 pe-0.5"
								>
									<Tooltip content={$i18n.t('Generate')}>
										<button
											class="flex size-5 items-center justify-center self-center dark:hover:text-base-0 transition disabled:cursor-not-allowed"
											id="generate-title-button"
											aria-label={$i18n.t('Generate')}
											disabled={(note?.user_id !== $user?.id && $user?.role !== 'admin') ||
												titleGenerating}
											on:mouseenter={() => {
												ignoreBlur = true;
											}}
											on:blur={() => {
												titleInputFocused = false;
												changeDebounceHandler();
											}}
											on:click={(e) => {
												e.preventDefault();
												e.stopImmediatePropagation();
												e.stopPropagation();

												generateTitleHandler();
												titleInputFocused = false;
											}}
										>
											<Sparkles strokeWidth="1.5" />
										</button>
									</Tooltip>
								</div>
							{/if}

							<div class="flex items-center gap-0.5 shrink-0">
								{#if note?.write_access}
									{#if editor && !showSource}
										<div>
											<div class="flex items-center gap-0.5 self-center min-w-fit" dir="ltr">
												<button
													class="self-center p-1 hover:enabled:bg-base-1000/5 dark:hover:enabled:bg-base-0/5 dark:hover:enabled:text-base-0 hover:enabled:text-base-1000 rounded-md transition disabled:cursor-not-allowed disabled:text-base-500 disabled:hover:text-base-500"
													aria-label={$i18n.t('Undo')}
													on:click={() => {
														editor.chain().focus().undo().run();
													}}
													disabled={!editor.can().undo()}
												>
													<ArrowUturnLeft className="size-4" />
												</button>

												<button
													class="self-center p-1 hover:enabled:bg-base-1000/5 dark:hover:enabled:bg-base-0/5 dark:hover:enabled:text-base-0 hover:enabled:text-base-1000 rounded-md transition disabled:cursor-not-allowed disabled:text-base-500 disabled:hover:text-base-500"
													aria-label={$i18n.t('Redo')}
													on:click={() => {
														editor.chain().focus().redo().run();
													}}
													disabled={!editor.can().redo()}
												>
													<ArrowUturnRight className="size-4" />
												</button>
											</div>
										</div>
									{/if}
								{/if}

								{#if commentsEnabled}
									<Dropdown
										show={!!currentNoteComments}
										role="dialog"
										ariaLabel={$i18n.t('Comments')}
										align="end"
										maxHeight="min(36rem, calc(100dvh - 6rem))"
										contentClass="w-[min(24rem,calc(100vw-2rem))] h-[min(36rem,calc(100dvh-6rem))] rounded-3xl border border-base-100/50 dark:border-base-800/50 bg-base-0 dark:bg-base-900 shadow-lg overflow-hidden! z-50"
										onOpenChange={(open) => {
											if (!open) currentNoteComments = null;
											else currentNoteComments ??= { resource_type: 'note', resource_id: note.id };
										}}
									>
										<CommentButton
											className="flex items-center justify-center p-1 bg-transparent hover:bg-base-0/5 transition rounded-lg"
											onComment={(request) =>
												(currentNoteComments = currentNoteComments ? null : request)}
											resource={{ resource_type: 'note', resource_id: note.id }}
										/>
										<div slot="content" class="h-full">
											{#if currentNoteComments}
												{#key `${$user.id}:${note.id}:${currentNoteComments.comment_id ?? ''}`}
													<CommentsPanel
														bind:view={currentNoteComments}
														onClose={() => (currentNoteComments = null)}
													/>
												{/key}
											{/if}
										</div>
									</Dropdown>
								{/if}

								<NoteMenu
									bind:autoFormat
									showAutoFormat={note?.write_access ?? false}
									bind:source={showSource}
									showSourceToggle={!!editor}
									onUploadFiles={note?.write_access ? uploadNoteFilesHandler : null}
									onAddProperty={note?.write_access ? addProperty : null}
									onAccess={note?.write_access &&
									($user?.permissions?.sharing?.notes || $user?.role === 'admin') &&
									(note?.user_id === $user?.id || $user?.role === 'admin')
										? () => {
												savedAccessGrants = structuredClone(note.access_grants ?? []);
												showAccessControlModal = true;
											}
										: null}
									onHistory={() => (showHistory = true)}
									folderId={note?.folder_id}
									onMove={note?.user_id === $user?.id ? moveHandler : null}
									onDownload={(type) => {
										downloadHandler(type);
									}}
									onCopyLink={async () => {
										const baseUrl = window.location.origin;
										const res = await copyToClipboard(`${baseUrl}/notes/${note.id}`);

										if (res) {
											toast.success($i18n.t('Copied link to clipboard'));
										} else {
											toast.error($i18n.t('Failed to copy link'));
										}
									}}
									onCopyToClipboard={async () => {
										const res = await copyToClipboard(
											activePage.content.md,
											editor && !editor.isEmpty ? editor.getHTML() : DOMPurify.sanitize(editorHtml),
											true
										).catch((error) => {
											toast.error(`${error}`);
											return null;
										});

										if (res) {
											toast.success($i18n.t('Copied to clipboard'));
										}
									}}
									onDelete={() => {
										showDeleteConfirm = true;
									}}
									isPinned={isPinned($pins, 'note', note.id)}
									onPin={() => togglePin(getAccessToken(), 'note', note.id)}
								>
									<button
										type="button"
										class="p-1 bg-transparent hover:bg-base-0/5 transition rounded-lg"
										aria-label={$i18n.t('Note Menu')}
									>
										<EllipsisHorizontal className="size-5" />
									</button>
								</NoteMenu>

								{#if liveParticipants.length > 0}
									<div class="ms-1 me-0.5">
										<ChatParticipants
											participants={liveParticipants}
											onSelect={goToParticipant}
											mode="presence"
											avatarClass="size-5"
										/>
									</div>
								{/if}

								{#if !note?.write_access}
									<div class="shrink-0 text-xs text-base-500 px-2 py-1">
										{$i18n.t('Read-Only Access')}
									</div>
								{/if}
							</div>
						</div>
					</div>

					<div class="  px-1.5">
						<div
							class=" flex w-full bg-transparent overflow-x-auto scrollbar-none"
							on:wheel={(e) => {
								if (e.deltaY !== 0) {
									e.preventDefault();
									e.currentTarget.scrollLeft += e.deltaY;
								}
							}}
						>
							<div
								class="flex gap-0.5 items-center text-xs font-normal text-base-500 dark:text-base-500 w-full"
							>
								<div class="min-w-0 max-w-40 ps-2 pe-1">
									<button
										class="flex max-w-full items-center gap-1 bg-transparent text-xs text-base-500 hover:text-base-900 dark:hover:text-base-100 transition"
										aria-expanded={showNoteTabs}
										aria-controls="note-tabs-panel"
										bind:this={pagesToggleElement}
										on:click={() => {
											showNoteTabs = !showNoteTabs;
										}}
										><span class="sr-only">{$i18n.t('Toggle pages')}</span><span class="truncate"
											>{activePage?.id === 'main' && activePage.inherit_note_title !== false
												? note.title || $i18n.t('Untitled')
												: activePage?.title}</span
										><ChevronDown className="size-3 shrink-0" /></button
									>
								</div>
								<div class=" flex items-center gap-1 w-fit py-1 px-1.5 rounded-lg min-w-fit">
									<!-- check for same date, yesterday, last week, and other -->

									{#if dayjs(note.created_at / 1000000)
										.locale($i18n.language)
										.isSame(dayjs().locale($i18n.language), 'day')}
										<span
											>{dayjs(note.created_at / 1000000)
												.locale($i18n.language)
												.format($i18n.t('[Today at] h:mm A'))}</span
										>
									{:else if dayjs(note.created_at / 1000000)
										.locale($i18n.language)
										.isSame(dayjs().locale($i18n.language).subtract(1, 'day'), 'day')}
										<span
											>{dayjs(note.created_at / 1000000)
												.locale($i18n.language)
												.format($i18n.t('[Yesterday at] h:mm A'))}</span
										>
									{:else if dayjs(note.created_at / 1000000)
										.locale($i18n.language)
										.isAfter(dayjs().subtract(7, 'day'), 'day')}
										<span
											>{dayjs(note.created_at / 1000000)
												.locale($i18n.language)
												.format($i18n.t('[Last] dddd [at] h:mm A'))}</span
										>
									{:else}
										<span
											>{dayjs(note.created_at / 1000000)
												.locale($i18n.language)
												.format('L')}</span
										>
									{/if}
								</div>

								{#if editor}
									<div class="flex items-center gap-1 px-1 min-w-fit">
										<div>
											{$i18n.t('{{COUNT}} words', {
												COUNT: wordCount
											})}
										</div>
										<div>
											{$i18n.t('{{COUNT}} characters', {
												COUNT: charCount
											})}
										</div>
									</div>
								{/if}
							</div>
						</div>
					</div>

					{#if previousPage}
						<div
							role="status"
							class="mx-3 mt-2 mb-1 flex items-center gap-3 rounded-xl bg-base-50 px-3 py-1.5 text-xs text-base-600 dark:bg-base-850 dark:text-base-300"
						>
							<span class="min-w-0 flex-1"
								>{$i18n.t(
									'A page changed elsewhere. Your previous text is available to download.'
								)}</span
							>
							<button
								type="button"
								class="shrink-0 text-base-900 transition hover:underline dark:text-base-100"
								on:click={() =>
									saveAs(
										new Blob([previousPage.content.md], { type: 'text/markdown' }),
										`${previousPage.title}.md`
									)}>{$i18n.t('Download')}</button
							>
							<button
								type="button"
								class="shrink-0 text-base-500 transition hover:text-base-900 dark:text-base-400 dark:hover:text-base-100"
								on:click={() => (previousPage = null)}>{$i18n.t('Dismiss')}</button
							>
						</div>
					{/if}
					<div class="relative flex min-h-0 flex-1">
						<NotePanel
							bind:show={showNoteTabs}
							ariaLabel={$i18n.t('Pages')}
							side="left"
							panelWidth={280}
							minWidth={180}
							closeOnDragBelowMinWidth={false}
							resizerId="note-tabs-resizer"
							storageKey={`note-tabs-width:${$user?.id}`}
							floating
						>
							<NoteTabs
								onClose={async () => {
									showNoteTabs = false;
									await tick();
									pagesToggleElement?.focus();
								}}
								pages={note.data.pages.map((page) =>
									page.id === 'main' && page.inherit_note_title !== false
										? { ...page, title: note.title || $i18n.t('Untitled') }
										: page
								)}
								activeId={activePageId}
								editable={note.write_access}
								busy={pageBusy}
								onSelect={async (pageId) => {
									await selectPage(pageId);
									if ($mobile) showNoteTabs = false;
								}}
								onAction={pageAction}
								onCopyLink={async (pageId) => {
									await copyToClipboard(
										`${window.location.origin}/notes/${id}?page=${encodeURIComponent(pageId)}`
									);
									toast.success($i18n.t('Copied link to clipboard'));
								}}
								onDownload={(pageId, format) => downloadHandler(format, pageId)}
								showTree={panelView === 'pages'}
								onLinkDrop={note.write_access
									? (pageId, x, y) => {
											const pos = editor?.view.posAtCoords({ left: x, top: y })?.pos;
											if (pos === undefined) return;
											editor
												.chain()
												.focus()
												.insertContentAt(pos, {
													type: 'noteLink',
													attrs: { noteId: note.id, pageId }
												})
												.run();
										}
									: null}
							>
								<div slot="title" role="tablist" class="flex items-center gap-2.5">
									{#each [['pages', $i18n.t('Pages')], ['outline', $i18n.t('Outline')], ['links', $i18n.t('Links')]] as [view, label]}
										<button
											type="button"
											role="tab"
											aria-selected={panelView === view}
											class="transition {panelView === view
												? 'text-base-900 dark:text-base-100'
												: 'hover:text-base-800 dark:hover:text-base-200'}"
											on:click={() => (panelView = view)}>{label}</button
										>
									{/each}
								</div>
								{#if panelView !== 'pages'}
									<NoteSidePanel
										{editor}
										noteId={note.id}
										pageId={activePageId}
										{directory}
										view={panelView}
										onOpen={openTarget}
									/>
								{/if}
							</NoteTabs>
						</NotePanel>
						<div class="relative min-w-0 flex-1 h-full flex flex-col">
							<div
								class="min-w-0 flex-1 h-full overflow-auto px-3 pb-32 relative flex flex-col"
								id="note-content-container"
								bind:this={noteContent}
								role="tabpanel"
								aria-label={activePage?.id === 'main' && activePage.inherit_note_title !== false
									? note.title || $i18n.t('Untitled')
									: activePage?.title}
							>
								{#if showSource}
									<textarea
										class="pt-2 flex-1 min-h-[12rem] w-full resize-none bg-transparent text-sm outline-hidden [field-sizing:content]"
										aria-label={$i18n.t('Markdown')}
										placeholder={$i18n.t('Write something...')}
										readonly={!note?.write_access}
										bind:value={sourceText}
										on:input={applySource}
									/>
								{/if}
								{#if activePageId === note.data.pages[0].id}
									<NoteProperties
										bind:this={propertiesElement}
										properties={note.meta?.properties ?? {}}
										editable={note.write_access}
										knownTypes={Object.assign(
											{},
											...(graph?.notes ?? []).map((other) => other.property_types ?? {})
										)}
										onChange={saveProperties}
									/>
								{/if}
								<div
									class:hidden={showSource}
									use:commentSurface={{
										resource_type: 'note',
										resource_id: note.id,
										target_type: 'note_page',
										target_id: activePageId,
										surface_id: activePageId,
										content_hash: () =>
											note.write_access
												? contentHash(noteCommentText(activePage.content))
												: savedCommentHashes[activePageId],
										toolbar_id: selectionCommentsEnabled ? `note-${note.id}-formatting` : undefined,
										prepare: flushActivePage,
										onComment: (target) =>
											(currentNoteComments = {
												resource_type: 'note',
												resource_id: note.id,
												...target
											})
									}}
								>
									{#each [activePage] as renderedPage (`${note.id}:${renderedPage.id}:${renderedPage.generation}:${autoFormat}`)}
										<RichTextInput
											{autoFormat}
											bind:this={inputElement}
											on:editor={(event) => {
												editor = event.detail;
												focusOpenedNote(event.detail);
											}}
											id={`note-${note.id}-${renderedPage.id}`}
											className="input-prose-sm ps-4 pe-0.5 pt-2 flex-1 min-h-[12rem]"
											json={true}
											bind:value={renderedPage.content.json}
											html={editorHtml}
											fileIds={renderedPage.content.file_ids}
											extensions={noteExtensions}
											floatingMenu={false}
											documentId={activeDocumentId}
											bind:cursorTarget
											collaboration={true}
											socket={$socket}
											user={$user}
											dragHandle={true}
											link={true}
											image={true}
											attachments={true}
											placeholder={$i18n.t('Write something...')}
											editable={note?.write_access}
											onComment={selectionCommentsEnabled ? commentOnSelection : null}
											onSelectionUpdate={({ editor }) => {
												const { from, to } = editor.state.selection;
												const selectedText = editor.state.doc.textBetween(from, to, ' ');

												if (selectedText.length === 0) {
													selectedContent = null;
												} else {
													selectedContent = {
														text: selectedText,
														from: from,
														to: to
													};
												}
											}}
											onChange={(content) => {
												renderedPage.content.json = content.json;
												renderedPage.content.html = content.html;
												renderedPage.content.md = content.md;
											}}
											fileHandler={true}
											onFileDrop={(currentEditor, files, pos) =>
												inputFilesHandler(files, currentEditor, pos)}
											onFilePaste={() => {}}
											on:paste={(event) => {
												const e = event.detail.event || event;
												const pasted = Array.from(e.clipboardData?.files ?? []);
												if (pasted.length) {
													e.preventDefault();
													inputFilesHandler(pasted);
												}
											}}
										/>
									{/each}
								</div>
							</div>
						</div>
						{#if note}
							<!-- The composer keeps its position; expanding only grows the conversation above it. -->
							<!-- Collapsed, it floats over the page on the same fade as the folder composer. -->
							<!-- It sits on the whole row, so the pages panel doesn't shift it. -->
							<div
								class="pointer-events-none absolute inset-x-0 bottom-0 z-30 flex flex-col {noteChatExpanded
									? ''
									: 'pt-8'}"
							>
								{#if noteChatExpanded}
									<!-- The fade stays at the composer's height, so text beside the open chat stays readable. -->
									<div
										class="absolute inset-x-0 bottom-0 h-36 bg-linear-to-t from-base-0 from-40% to-transparent dark:from-base-900"
									></div>
								{:else}
									<div
										class="absolute inset-0 bg-linear-to-t from-base-0 from-40% to-transparent transition-opacity duration-200 dark:from-base-900 {noteChatOpen
											? ''
											: 'opacity-0'}"
									></div>
								{/if}
								<div class="relative flex justify-center">
									<!-- Side padding lives on the column so the composer keeps its box in both states. -->
									<!-- Folded, only the pill takes the pointer; the composer stays mounted underneath it. -->
									<div
										role="presentation"
										class="relative flex w-full max-w-3xl flex-col rounded-t-3xl border border-b-0 {noteChatExpanded
											? 'h-[min(60dvh,36rem)] border-base-100/40 bg-base-0 pt-1.5 dark:border-base-800/25 dark:bg-base-900'
											: 'border-transparent'} {noteChatOpen ? 'pointer-events-auto' : ''}"
										on:mouseenter={() => (noteChatHovered = true)}
										on:mouseleave={() => (noteChatHovered = false)}
										on:focusin={() => (noteChatEngaged = true)}
									>
										{#if !noteChatOpen}
											<button
												type="button"
												class="pointer-events-auto absolute bottom-3.5 left-1/2 z-10 flex h-6 w-32 -translate-x-1/2 items-center justify-center rounded-full bg-base-100/70 text-base-500 backdrop-blur-sm transition hover:text-base-800 dark:bg-base-800/60 dark:text-base-400 dark:hover:text-base-100"
												on:click={async () => {
													noteChatEngaged = true;
													await tick();
													noteChatMessageInput?.focus({ preventScroll: true });
												}}
											>
												<Spark className="size-3" strokeWidth="2" />
												<span class="sr-only">{$i18n.t('Chat')}</span>
											</button>
										{/if}
										<div
											class="flex min-h-0 flex-1 flex-col transition-[opacity,translate,visibility] duration-200 {noteChatOpen
												? ''
												: 'invisible translate-y-2 opacity-0'}"
										>
											{#if !noteChatExpanded}
												<button
													type="button"
													class="mb-0.5 ms-3 flex max-w-full items-center gap-1 self-start rounded-lg px-1.5 py-0.5 text-xs text-base-500 transition hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
													aria-expanded="false"
													bind:this={noteChatExpandButtonElement}
													on:click={async () => {
														noteChatExpanded = true;
														await tick();
														if (!$mobile && document.activeElement === document.body)
															noteChatMessageInput?.focus({ preventScroll: true });
													}}
												>
													<ChevronUp className="size-3 shrink-0" strokeWidth="2" />
													<span class="truncate"
														>{noteChats.find((chat) => chat.id === noteChatId)?.title ||
															$i18n.t('Chat')}</span
													>
													<span class="sr-only">{$i18n.t('Expand')}</span></button
												>
											{/if}
											<div class="flex min-h-0 flex-1 flex-col">
												{#if !noteChatLoading && (noteChatId || noteChatDraftKey)}
													{#key note.id}
														<Chat
															embedded={true}
															chatIdProp={noteChatId ?? ''}
															embeddedChats={noteChats}
															embeddedDraftKey={noteChatDraftKey}
															suggestedPrompts={noteChatSuggestedPrompts}
															selectedText={selectedContent?.text ?? ''}
															notePageId={activePageId}
															noteFiles={noteAttachmentFiles}
															embeddedCollapsed={!noteChatExpanded}
															embeddedInset
															onRecordedAudio={noteAudioHandler}
															bind:messageInput={noteChatMessageInput}
															bind:prompt={noteChatPrompt}
															onCollapseEmbedded={async () => {
																noteChatExpanded = false;
																await tick();
																if (document.activeElement === document.body)
																	noteChatExpandButtonElement?.focus();
															}}
															onBeforeNoteSubmit={async () => {
																noteChatExpanded = true;
																await flushActivePage();
															}}
															onInsertToNote={note?.write_access ? insertToNote : null}
															onNewEmbeddedChat={createNoteChat}
															onCreateEmbeddedChat={createNoteChatOnFirstMessage}
															onSelectEmbeddedChat={(chatId) => {
																if (!chatId || chatId === noteChatId) return;
																noteChatId = chatId;
																noteChatDraftKey = '';
															}}
															onDeleteEmbeddedChat={deleteNoteChat}
															onEmbeddedChatTitle={(chatId, title) => {
																noteChats = noteChats.map((chat) =>
																	chat.id === chatId
																		? {
																				...chat,
																				title,
																				chat: {
																					...(chat.chat ?? {}),
																					title
																				}
																			}
																		: chat
																);
															}}
														/>
													{/key}
												{/if}
											</div>
										</div>
									</div>
								</div>
							</div>
						{/if}
					</div>
				</div>
			{/if}
		</div>
	</div>
</div>
