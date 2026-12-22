<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getPageContext } from '$lib/utils/page';
	const { active } = getPageContext();
	import { v4 as uuidv4 } from 'uuid';
	import { onDestroy, getContext, tick, type Snippet } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { copyToClipboard } from '$lib/utils';
	import { mobile } from '$lib/stores';
	import Drawer from '$lib/components/common/Drawer.svelte';
	import ResizableSidePanel from '$lib/components/common/ResizableSidePanel.svelte';
	import { marked } from 'marked';
	import DOMPurify from 'dompurify';
	import { downloadSkillBlob as saveAs } from '$lib/apis/skills';
	import FileTypeIcon from '$lib/components/chat/FileNav/FileTypeIcon.svelte';
	import FileEntryRow from '$lib/components/chat/FileNav/FileEntryRow.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Folder from '$lib/components/icons/Folder.svelte';
	import ArrowUpTray from '$lib/components/icons/ArrowUpTray.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import LockClosed from '$lib/components/icons/LockClosed.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import FileCodeEditor from '$lib/components/chat/FileNav/FileCodeEditor.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DiffEditorModal from '$lib/components/common/DiffEditorModal.svelte';
	import {
		getSkillFiles,
		getSkillFile,
		skillError,
		type SkillFile,
		type SkillFileSummary,
		type SkillFileOperation
	} from '$lib/apis/skills';
	import type { FileEntry } from '$lib/apis/machines';
	import { readDroppedFiles, type DroppedEntry } from '$lib/utils/drop';
	import FilesOverlay from '$lib/components/chat/MessageInput/FilesOverlay.svelte';

	export let version: Snippet;
	export let exports: Snippet;
	export let skillId = '';
	export let versionId: string | null = null;
	export let initialContent = '';
	export let initialFiles: SkillFile[] | null = null;
	export let readOnly = false;
	export let canExport = false;
	export let dirty = false;
	export let reloadKey = 0;
	export let initialPath = 'SKILL.md';
	export let onSave: () => Promise<void> = async () => {};
	export let onContentChange: (path: string, content: string) => void = () => {};
	const i18n = getContext<any>('i18n');
	type Draft = SkillFileSummary & {
		sourcePath?: string;
		content?: string;
		upload?: File;
		changed?: boolean;
	};
	let files: Draft[] = [];

	let emptyFolders: string[] = [];
	let currentPath = '';
	let expandedFolders = new Set<string>();
	let selected = 'SKILL.md';
	let showFileDrawer = false;
	let sidebarWidth = 256;
	let codeEditor: FileCodeEditor | undefined;
	let showComparison = false;
	let comparison: { path: string; content: string; key: string; request: number } | null = null;
	let value = '';
	let loadedValue = '';
	let loadedPath = '';
	let objectUrl = '';
	let previewHtml = '';
	let preview = false;
	let resourceUrls: string[] = [];
	let loading = false;
	let loadError = '';
	let loadKey = '';
	let requestId = 0;
	let folderInput: HTMLInputElement;
	let uploadInput: HTMLInputElement;
	let selectedPaths = new Set<string>();
	let creating: 'file' | 'directory' | null = null;
	let newName = '';
	let newNameInput: HTMLInputElement;
	let dialog = { show: false, title: '', input: false, value: '', action: (_: string) => {} };
	const dragType = `application/x-skill-file-${uuidv4()}`;

	const ask = (title: string, input: boolean, action: (value: string) => void, value = '') => {
		dialog = { show: true, title, input, value, action };
	};
	const validPath = (path: string) =>
		!!path && !/[\\\x00:]/.test(path) && path.split('/').every((p) => p && p !== '.' && p !== '..');
	const validatePaths = (paths: string[]) => {
		if (
			new Set(paths).size !== paths.length ||
			paths.some(
				(p) => !validPath(p) || paths.some((other) => other !== p && p.startsWith(other + '/'))
			)
		)
			throw new Error('Invalid or conflicting file path');
	};
	const cancelCreate = () => {
		creating = null;
		newName = '';
	};
	const startCreate = async (type: 'file' | 'directory') => {
		if (readOnly) return;
		creating = type;
		newName = '';
		await tick();
		newNameInput?.focus();
	};
	const submitCreate = () => {
		if (!creating) return;
		if (readOnly || !newName.trim()) {
			cancelCreate();
			return;
		}
		const path = currentPath + newName.trim();
		try {
			validatePaths([...files.map((file) => file.path), path]);
			if (emptyFolders.some((folder) => folder === path || folder.startsWith(path + '/')))
				throw new Error('A file or folder already exists at this path');
			const type = creating;
			cancelCreate();
			expandParents(path);
			if (type === 'directory') emptyFolders = [...emptyFolders, path];
			else {
				files = [...files, { path, content: '', size: 0, changed: true }];
				dirty = true;
				open(path);
			}
		} catch (error) {
			toast.error(skillError(error));
		}
	};
	const clearUrls = () => {
		if (objectUrl) URL.revokeObjectURL(objectUrl);
		resourceUrls.forEach((url) => URL.revokeObjectURL(url));
		objectUrl = '';
		resourceUrls = [];
		previewHtml = '';
	};
	const flush = () => {
		if (loadedPath && codeEditor) value = codeEditor.getValue();
		const file = files.find((f) => f.path === loadedPath);
		if (file && !readOnly && value !== loadedValue) {
			onContentChange(loadedPath, value);
			file.content = value;
			file.changed = true;
			file.size = new TextEncoder().encode(value).length;
			files = [...files];
			loadedValue = value;
			dirty = true;
		}
	};
	const copyContent = async () => {
		if (loading || loadError || !loadedPath || objectUrl) return;
		if (await copyToClipboard(codeEditor?.getValue() ?? value))
			toast.success($i18n.t('Copied to clipboard'));
		else toast.error($i18n.t('Could not copy to clipboard. Please try again.'));
	};
	const compareRevision = () => {
		if (readOnly || loading || loadError || !loadedPath || objectUrl) return;
		flush();
		comparison = { path: loadedPath, content: value, key: loadKey, request: requestId };
		preview = false;
		showComparison = true;
	};
	const applyComparison = (content: string) => {
		if (
			readOnly ||
			!comparison ||
			comparison.path !== loadedPath ||
			comparison.key !== loadKey ||
			comparison.request !== requestId ||
			!files.some((file) => file.path === comparison?.path)
		)
			throw new Error($i18n.t('The file has changed. Reopen the comparison before applying.'));
		codeEditor?.setValue(content);
		value = content;
		flush();
	};
	const fileDrawer = () => ({ destroy: flush });
	$: if (!$mobile) showFileDrawer = false;
	$: if (loadedPath && value !== loadedValue && !readOnly) {
		dirty = true;
		onContentChange(loadedPath, value);
	}
	const blobFor = async (file: Draft) => {
		if (file.content !== undefined)
			return new Blob([
				file.encoding === 'base64'
					? Uint8Array.from(atob(file.content), (c) => c.charCodeAt(0))
					: file.content
			]);
		if (file.upload) return file.upload;
		return getSkillFile(getAccessToken(), skillId, versionId!, file.sourcePath || file.path);
	};
	const resolveRelative = (href: string, base: string) => {
		if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith('/') || href.startsWith('#'))
			return null;
		const parts = base.split('/').slice(0, -1);
		let decoded: string;
		try {
			decoded = decodeURIComponent(href.split(/[?#]/)[0]);
		} catch {
			return null;
		}
		for (const part of decoded.split('/')) {
			if (part === '..') {
				if (!parts.length) return null;
				parts.pop();
			} else if (part && part !== '.') parts.push(part);
		}
		return parts.join('/');
	};
	const renderPreview = async () => {
		flush();
		const request = requestId;
		const document = new DOMParser().parseFromString(
			DOMPurify.sanitize(await marked.parse(value)),
			'text/html'
		);
		for (const image of Array.from(document.querySelectorAll('img'))) {
			const path = resolveRelative(image.getAttribute('src') || '', selected);
			image.removeAttribute('src');
			const file = files.find((f) => f.path === path);
			if (file && /\.(png|jpe?g|gif|webp|avif)$/i.test(file.path)) {
				const url = URL.createObjectURL(await blobFor(file));
				if (request !== requestId) {
					URL.revokeObjectURL(url);
					return;
				}
				resourceUrls.push(url);
				image.src = url;
			}
		}
		for (const link of Array.from(document.querySelectorAll('a'))) {
			const href = link.getAttribute('href') || '';
			const path = resolveRelative(href, selected);
			if (path) {
				link.dataset.skillPath = path;
				link.href = '#';
			} else if (/^https?:\/\//i.test(href)) {
				link.target = '_blank';
				link.rel = 'noopener noreferrer';
			} else link.removeAttribute('href');
		}
		if (request === requestId) previewHtml = document.body.innerHTML;
	};
	const expandParents = (path: string) => {
		const parts = path.split('/');
		for (let index = 1; index < parts.length; index++)
			expandedFolders.add(parts.slice(0, index).join('/'));
		expandedFolders = new Set(expandedFolders);
	};
	const open = async (path: string, reveal = true) => {
		flush();
		clearUrls();
		preview = false;
		selected = path;
		loadedPath = '';
		value = '';
		loadedValue = '';
		loadError = '';
		const file = files.find((f) => f.path === path);
		if (!file) return;
		expandParents(path);
		currentPath = path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : '';
		if (reveal && $mobile) showFileDrawer = true;
		const request = ++requestId;
		loading = true;
		try {
			const blob = await blobFor(file);
			if (request !== requestId) return;
			if (file.encoding === 'base64') objectUrl = URL.createObjectURL(blob);
			else {
				const text = await blob.text();
				if (request !== requestId) return;
				value = text;
				loadedValue = text;
				loadedPath = path;
			}
		} catch (error) {
			loadError = skillError(error);
		} finally {
			if (request === requestId) loading = false;
		}
	};
	const load = async () => {
		showFileDrawer = false;
		cancelCreate();
		++requestId;
		clearUrls();
		loadedPath = '';
		value = '';
		loadedValue = '';
		files = [];
		emptyFolders = [];
		dirty = false;
		loadError = '';
		loading = true;
		const key = loadKey;
		try {
			if (versionId) {
				const result = await getSkillFiles(getAccessToken(), skillId, versionId);
				if (key !== loadKey) return;
				files = result.files.map((file: SkillFileSummary) => ({ ...file, sourcePath: file.path }));
			} else
				files = (initialFiles || [{ path: 'SKILL.md', content: initialContent }]).map((file) => ({
					...file,
					size: 0,
					changed: true
				}));
			currentPath = '';
			expandedFolders = new Set();
			selectedPaths = new Set();
			await open(files.some((f) => f.path === initialPath) ? initialPath : 'SKILL.md', false);
		} catch (error) {
			loadError = skillError(error);
			loading = false;
		}
	};
	$: if (`${versionId ? skillId : 'new'}:${versionId}:${reloadKey}` !== loadKey) {
		loadKey = `${versionId ? skillId : 'new'}:${versionId}:${reloadKey}`;
		load();
	}
	const toggleFolder = (path: string) => {
		cancelCreate();
		path = path.replace(/\/$/, '');
		if (expandedFolders.has(path)) {
			expandedFolders.delete(path);
			currentPath = path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : '';
		} else {
			expandedFolders.add(path);
			currentPath = path + '/';
		}
		expandedFolders = new Set(expandedFolders);
	};
	$: rows = (() => {
		const directories = new Map<string, Map<string, FileEntry>>();
		for (const file of [...files, ...emptyFolders.map((path) => ({ path: path + '/', size: 0 }))]) {
			const parts = file.path.split('/');
			parts.forEach((name, index) => {
				if (!name) return;
				const parent = parts.slice(0, index).join('/');
				if (!directories.has(parent)) directories.set(parent, new Map());
				directories.get(parent)!.set(name, {
					name,
					type: index < parts.length - 1 ? 'directory' : 'file',
					size: file.size,
					modified: 0,
					writable: !readOnly
				});
			});
		}
		const result: { entry: FileEntry; path: string; depth: number }[] = [];
		const append = (parent: string, depth: number) => {
			const entries = [...(directories.get(parent)?.values() || [])].sort((a, b) =>
				a.type !== b.type ? (a.type === 'directory' ? -1 : 1) : a.name.localeCompare(b.name)
			);
			for (const entry of entries) {
				const path = parent ? `${parent}/${entry.name}` : entry.name;
				result.push({ entry, path, depth });
				if (entry.type === 'directory' && expandedFolders.has(path)) append(path, depth + 1);
			}
		};
		append('', 0);
		return result;
	})();

	const rename = (path: string, destination: string) => {
		if (readOnly || path === 'SKILL.md') return;
		flush();
		try {
			if (!validPath(destination) || destination.startsWith(path + '/'))
				throw new Error('Invalid destination');
			const moved = files.map((file) =>
				file.path === path || file.path.startsWith(path + '/')
					? { ...file, path: destination + file.path.slice(path.length) }
					: file
			);
			validatePaths(moved.map((f) => f.path));
			files = moved;
			expandedFolders = new Set(
				[...expandedFolders].map((folder) =>
					folder === path || folder.startsWith(path + '/')
						? destination + folder.slice(path.length)
						: folder
				)
			);
			if (currentPath.startsWith(path + '/'))
				currentPath = destination + currentPath.slice(path.length);
			emptyFolders = emptyFolders.map((p) =>
				p === path || p.startsWith(path + '/') ? destination + p.slice(path.length) : p
			);
			if (selected === path || selected.startsWith(path + '/')) {
				selected = destination + selected.slice(path.length);
				loadedPath = selected;
			}
			dirty = true;
		} catch (error) {
			toast.error(skillError(error));
		}
	};
	const remove = (path: string) => {
		if (readOnly || path === 'SKILL.md') return;
		flush();
		files = files.filter((f) => f.path !== path && !f.path.startsWith(path + '/'));
		emptyFolders = emptyFolders.filter((p) => p !== path && !p.startsWith(path + '/'));
		expandedFolders = new Set(
			[...expandedFolders].filter((p) => p !== path && !p.startsWith(path + '/'))
		);
		if (currentPath.startsWith(path + '/')) currentPath = '';
		dirty = true;
		if (!files.some((f) => f.path === selected)) open('SKILL.md');
	};
	/** Adds files at their paths under the open folder; a folder without `file` is kept even if empty. */
	const upload = async (uploads: DroppedEntry[]) => {
		if (readOnly) return;
		flush();
		try {
			const drafts: Draft[] = [];
			for (const { path: relativePath, file } of uploads) {
				if (!file) continue;
				if (file.size > 10 * 1024 * 1024) throw new Error('Files must be at most 10 MiB');
				const path = currentPath + relativePath;
				const bytes = new Uint8Array(await file.arrayBuffer());
				let text: string | undefined;
				try {
					text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
					if (text.includes('\0')) text = undefined;
				} catch {}
				if (path === 'SKILL.md' && text === undefined) throw new Error('SKILL.md must be UTF-8');
				drafts.push({
					path,
					size: file.size,
					upload: file,
					content: text,
					encoding: text === undefined ? 'base64' : undefined,
					changed: true
				});
			}
			validatePaths([...files.map((f) => f.path), ...drafts.map((f) => f.path)]);
			// Only dropped folders that end up empty need keeping; the rest show through their files.
			const dropped = uploads
				.filter((entry) => !entry.file)
				.map((entry) => currentPath + entry.path);
			const paths = [...files, ...drafts].map((f) => f.path).concat(dropped, emptyFolders);
			const folders = dropped.filter(
				(folder) => !emptyFolders.includes(folder) && !paths.some((p) => p.startsWith(folder + '/'))
			);
			if (!drafts.length && !folders.length) return;
			files = [...files, ...drafts];
			emptyFolders = [...emptyFolders, ...folders];
			dirty = true;
		} catch (error) {
			toast.error(skillError(error));
		}
	};
	const fromInput = (list: FileList | null): DroppedEntry[] =>
		Array.from(list ?? []).map((file) => ({ path: file.webkitRelativePath || file.name, file }));

	// Files and folders dropped anywhere on the skill upload into the open folder, like the buttons.
	let dragging = false;
	const isFileDrag = (event: DragEvent) =>
		!readOnly && (event.dataTransfer?.types.includes('Files') ?? false);
	const dragOver = (event: DragEvent) => {
		if (!isFileDrag(event)) return;
		// Capture phase, so the code editor doesn't paste the file's text instead.
		event.preventDefault();
		event.stopPropagation();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
		dragging = true;
	};
	const dragLeave = (event: DragEvent) => {
		if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node))
			dragging = false;
	};
	const drop = async (event: DragEvent) => {
		dragging = false;
		if (!isFileDrag(event) || !event.dataTransfer) return;
		event.preventDefault();
		event.stopPropagation();
		try {
			await upload(await readDroppedFiles(event.dataTransfer));
		} catch (error) {
			toast.error(skillError(error));
		}
	};

	const download = async (path: string) => {
		flush();
		const file = files.find((f) => f.path === path);
		if (file)
			try {
				saveAs(await blobFor(file), path.split('/').pop() || 'file');
			} catch (error) {
				toast.error(skillError(error));
			}
	};
	const encoded = async (file: Draft): Promise<SkillFile> => {
		if (file.encoding !== 'base64')
			return { path: file.path, content: file.content ?? (await (await blobFor(file)).text()) };
		const blob = await blobFor(file);
		const content = await new Promise<string>((resolve, reject) => {
			const reader = new FileReader();
			reader.onload = () => resolve(String(reader.result).split(',')[1]);
			reader.onerror = reject;
			reader.readAsDataURL(blob);
		});
		return { path: file.path, content, encoding: 'base64' };
	};
	export const getFiles = async () => {
		flush();
		return Promise.all(files.map(encoded));
	};
	export const getOperations = async (): Promise<SkillFileOperation[]> => {
		flush();
		// Reconcile structural edits against original paths. New draft files never reach the server until save.
		const original = new Set(files.map((f) => f.sourcePath).filter(Boolean));
		const baseline = versionId
			? (await getSkillFiles(getAccessToken(), skillId, versionId)).files
			: [];
		const changes: SkillFileOperation[] = baseline
			.filter((f: SkillFileSummary) => !original.has(f.path) && f.path !== 'SKILL.md')
			.map((f: SkillFileSummary) => ({ op: 'delete', path: f.path }));
		// Put moved files from their immutable source, then remove old paths. This also supports swaps.
		for (const file of files)
			if (file.changed || file.sourcePath !== file.path)
				changes.push({ op: 'put', ...(await encoded(file)) });
		for (const file of files)
			if (
				file.sourcePath &&
				file.sourcePath !== file.path &&
				!files.some((f) => f.path === file.sourcePath)
			)
				changes.push({ op: 'delete', path: file.sourcePath });
		return changes;
	};
	onDestroy(() => {
		++requestId;
		clearUrls();
	});
</script>

<svelte:window
	on:keydown={(event) => {
		if (event.isComposing || event.keyCode === 229) return;
		if (
			$active &&
			event.key === 'Escape' &&
			!event.defaultPrevented &&
			!document.querySelector('.modal, [role="menu"], [data-dropdown]')
		)
			selectedPaths = new Set();
	}}
/>

<DiffEditorModal
	bind:show={showComparison}
	initialContent={comparison?.content ?? ''}
	filePath={comparison?.path ?? null}
	onApply={applyComparison}
	onClose={() => (comparison = null)}
/>

<ConfirmDialog
	bind:show={dialog.show}
	title={dialog.title}
	input={dialog.input}
	inputValue={dialog.value}
	on:confirm={(event) => dialog.action(event.detail)}
/>
<input
	type="file"
	multiple
	webkitdirectory
	bind:this={folderInput}
	hidden
	on:change={() => {
		upload(fromInput(folderInput.files));
		folderInput.value = '';
	}}
/>
<input
	type="file"
	multiple
	hidden
	bind:this={uploadInput}
	on:change={() => {
		if (!readOnly) upload(fromInput(uploadInput.files));
		uploadInput.value = '';
	}}
/>
<div
	class="relative flex h-full min-h-0 flex-col"
	role="region"
	aria-label={$i18n.t('Files')}
	on:dragover|capture={dragOver}
	on:dragleave={dragLeave}
	on:drop|capture={drop}
>
	<FilesOverlay show={dragging} />
	<div class="flex min-h-0 flex-1 flex-col md:flex-row">
		{#if $mobile}
			{@render fileList()}
		{:else}
			<ResizableSidePanel
				open
				side="left"
				bind:width={sidebarWidth}
				minWidth={180}
				maxWidth={480}
				minSiblingWidth={320}
				className="min-h-0"
				resizerId="skill-files-resizer"
			>
				{@render fileList()}
			</ResizableSidePanel>
			{@render fileContent()}
		{/if}
	</div>
</div>

{#if $mobile}
	<Drawer bind:show={showFileDrawer} className="h-full" ariaLabel={selected} onClose={flush}>
		<div class="h-full" use:fileDrawer>
			{@render fileContent()}
		</div>
	</Drawer>
{/if}

{#snippet fileContent()}
	<div
		class="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-base-0 dark:bg-base-900"
	>
		<div class="sr-only" aria-live="polite" aria-atomic="true">{loadError}</div>

		<div class="flex shrink-0 items-center gap-1 px-2.5 py-1.5 text-xs">
			{#if $mobile}
				<button
					type="button"
					aria-label={$i18n.t('Back to files')}
					class="flex shrink-0 items-center gap-1 whitespace-nowrap py-0.5 pe-1 text-base-500 hover:text-base-900 dark:hover:text-base-100"
					on:click={() => {
						flush();
						showFileDrawer = false;
					}}
				>
					<ChevronLeft className="size-3.5" />{$i18n.t('Back')}
				</button>
			{/if}
			<span class="min-w-0 flex-1 truncate text-base-500" title={selected}>{selected}</span>
			{#if !readOnly && loadedPath && !objectUrl && !loading && !loadError}
				<button
					type="button"
					class="rounded-lg px-1.5 py-0.5 text-base-500 transition hover:text-base-900 dark:hover:text-base-100"
					on:click={compareRevision}>{$i18n.t('Compare revision')}</button
				>
			{/if}
			{#if /\.md$/i.test(selected) && !loading}<button
					type="button"
					class="rounded-lg px-1.5 py-0.5 text-base-500 transition hover:text-base-900 dark:hover:text-base-100"
					on:click={async () => {
						preview = !preview;
						if (preview) await renderPreview();
					}}>{preview ? $i18n.t('Edit') : $i18n.t('Preview')}</button
				>{/if}
			{#if loadedPath && !objectUrl && !loading && !loadError}
				<button
					type="button"
					aria-label={$i18n.t('Copy content')}
					class="shrink-0 rounded-lg px-1.5 py-0.5 text-base-500 transition hover:text-base-900 dark:hover:text-base-100"
					on:click={copyContent}>{$i18n.t('Copy')}</button
				>
			{/if}
			<button
				type="button"
				class="rounded-lg px-1.5 py-0.5 text-base-500 transition hover:text-base-900 dark:hover:text-base-100"
				on:click={() => download(selected)}>{$i18n.t('Download')}</button
			>
		</div>
		{#if loadError}<p class="p-3 text-red-500">{loadError}</p>
		{:else if loading}<p class="p-3 text-xs">{$i18n.t('Loading...')}</p>
		{:else if objectUrl}
			{#if /\.(png|jpe?g|gif|webp|avif)$/i.test(selected)}<img
					src={objectUrl}
					alt={selected}
					class="min-h-0 object-contain p-3"
				/>
			{:else if /\.pdf$/i.test(selected)}<iframe
					title={selected}
					src={objectUrl}
					sandbox=""
					class="min-h-0 flex-1"
				></iframe>
			{:else}<p class="p-3 text-xs text-base-500">
					{$i18n.t('Binary file. Download to open.')}
				</p>{/if}
		{:else if preview}
			<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
			<div
				class="prose dark:prose-invert min-h-0 max-w-none flex-1 overflow-auto p-4"
				on:click={(event) => {
					const link = (event.target as Element).closest('a[data-skill-path]') as HTMLAnchorElement;
					if (link) {
						event.preventDefault();
						const path = link.dataset.skillPath!;
						if (files.some((f) => f.path === path)) open(path);
						else toast.error($i18n.t('File not found.'));
					}
				}}
			>
				{@html previewHtml}
			</div>
		{:else}<div class="min-h-0 flex-1">
				<FileCodeEditor
					bind:this={codeEditor}
					bind:value
					filePath={selected}
					ariaLabel={selected === 'SKILL.md' ? $i18n.t('Skill Instructions') : selected}
					placeholder={selected === 'SKILL.md'
						? $i18n.t('Enter skill instructions in markdown...')
						: ''}
					{readOnly}
					onSave={async () => {
						flush();
						await onSave();
					}}
				/>
			</div>{/if}
	</div>
{/snippet}

{#snippet createInput()}
	{#if creating && !readOnly}
		<div
			class="flex h-7 items-center gap-1.5 pe-2"
			style:padding-left={`${26 + currentPath.split('/').filter(Boolean).length * 16}px`}
		>
			<FileTypeIcon name={newName} type={creating} />
			<input
				bind:this={newNameInput}
				bind:value={newName}
				class="min-w-0 flex-1 bg-transparent py-0.5 text-xs outline-hidden"
				placeholder={creating === 'file' ? $i18n.t('File name') : $i18n.t('Folder name')}
				aria-label={creating === 'file' ? $i18n.t('File name') : $i18n.t('Folder name')}
				on:keydown={(event) => {
					if (event.isComposing || event.keyCode === 229) return;
					if (event.key === 'Enter') {
						event.preventDefault();
						event.stopPropagation();
						submitCreate();
					}
					if (event.key === 'Escape') {
						event.preventDefault();
						event.stopPropagation();
						cancelCreate();
					}
				}}
				on:blur={submitCreate}
			/>
		</div>
	{/if}
{/snippet}

{#snippet fileList()}
	<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
	<div
		class="h-full min-h-0 w-full overflow-auto p-1.5"
		on:click={(event) => {
			if (event.target === event.currentTarget) selectedPaths = new Set();
		}}
	>
		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{$mobile && !showFileDrawer ? loadError : ''}
		</div>

		<div class="mb-1 flex w-full items-center">
			<div class="min-w-0 flex-1">{@render version()}</div>
			{#if readOnly}
				<Tooltip content={$i18n.t('Read Only')}>
					<span
						class="flex items-center px-0.5 text-base-400"
						role="img"
						aria-label={$i18n.t('Read Only')}><LockClosed className="size-3" /></span
					>
				</Tooltip>
			{/if}

			{#if !readOnly || canExport}
				<Dropdown closeOnSelect align="end">
					<button
						type="button"
						aria-label={$i18n.t('Actions')}
						class="flex h-7 w-6 shrink-0 items-center justify-center rounded-xl px-1 text-base-500 transition hover:text-base-900 dark:hover:text-base-100"
					>
						<EllipsisHorizontal className="size-4" />
					</button>
					<div slot="content">
						<DropdownMenu className="min-w-[10.625rem]">
							{#if !readOnly}
								<button
									type="button"
									class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100"
									on:click={() => startCreate('file')}
									><Plus className="size-3.5" />{$i18n.t('New File')}</button
								>
								<button
									type="button"
									class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100"
									on:click={() => startCreate('directory')}
									><Folder className="size-3.5" />{$i18n.t('New Folder')}</button
								>
								<button
									type="button"
									class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100"
									on:click={() => uploadInput.click()}
									><ArrowUpTray className="size-3.5" />{$i18n.t('Upload')}</button
								>
								<button
									type="button"
									class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100"
									on:click={() => folderInput.click()}
									><Folder className="size-3.5" />{$i18n.t('Upload Folder')}</button
								>
							{/if}
							{#if canExport}
								{#if !readOnly}<hr class="border-base-100 dark:border-base-800" />{/if}
								{@render exports()}
							{/if}
						</DropdownMenu>
					</div>
				</Dropdown>
			{/if}
			{#if !readOnly}
				<Tooltip content={$i18n.t('New File')}>
					<button
						type="button"
						aria-label={$i18n.t('New File')}
						class="px-1 py-1.5 rounded-xl bg-transparent transition text-xs flex items-center text-base-500 hover:text-base-900 dark:hover:text-base-100"
						on:click={() => startCreate('file')}
					>
						<svg
							xmlns="http://www.w3.org/2000/svg"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="1.5"
							class="w-4 h-4"
							aria-hidden="true"
						>
							<path stroke-linecap="round" d="M12 5v14M5 12h14" />
						</svg>
					</button>
				</Tooltip>
			{/if}
		</div>
		{#if $mobile && !showFileDrawer && loadError}
			<p class="p-3 text-xs text-red-500">{loadError}</p>
		{/if}
		{#if selectedPaths.size && !readOnly}<button
				type="button"
				class="px-2 text-xs"
				on:click={() =>
					ask($i18n.t('Delete selected files?'), false, () => {
						selectedPaths.forEach(remove);
						selectedPaths = new Set();
					})}>{$i18n.t('Delete selected')}</button
			>{/if}
		{#if !currentPath}{@render createInput()}{/if}
		<ul>
			{#each rows as { entry, path, depth } (path)}
				<FileEntryRow
					variant="workspace"
					{entry}
					currentPath=""
					fullPath={path}
					{depth}
					expanded={expandedFolders.has(path)}
					{dragType}
					active={entry.type === 'file' && selected === path}
					selected={selectedPaths.has(path)}
					selectionMode={selectedPaths.size > 0}
					parentWritable={!readOnly && path !== 'SKILL.md'}
					{selectedPaths}
					onOpen={(entry) => (entry.type === 'directory' ? toggleFolder(path) : open(path))}
					onSelect={(_, __, path) => {
						path = path.replace(/\/$/, '');
						selectedPaths.has(path) ? selectedPaths.delete(path) : selectedPaths.add(path);
						selectedPaths = new Set(selectedPaths);
					}}
					onToggleExpand={toggleFolder}
					onRename={(path, name) => rename(path, path.slice(0, path.lastIndexOf('/') + 1) + name)}
					onDelete={(path) =>
						ask($i18n.t('Delete this file or folder?'), false, () =>
							remove(path.replace(/\/$/, ''))
						)}
					onMove={(paths, destination) =>
						paths.forEach((path) => {
							path = path.replace(/\/$/, '');
							rename(path, destination + (path.split('/').pop() || 'file'));
						})}
					onDownload={download}
				/>
				{#if creating && !readOnly && entry.type === 'directory' && currentPath === path + '/'}
					<li>{@render createInput()}</li>
				{/if}
			{/each}
		</ul>
		{#if !rows.length}<p class="p-3 text-xs text-base-500">
				{$i18n.t('Empty folders are saved when they contain files.')}
			</p>{/if}
	</div>
{/snippet}
