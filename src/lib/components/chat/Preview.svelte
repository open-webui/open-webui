<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { getContext } from 'svelte';
	import type { Readable } from 'svelte/store';
	const i18n: any = getContext('i18n');

	import type { AppLayoutContext } from '$lib/types';
	import { goto } from '$app/navigation';
	import { createArtifact } from '$lib/apis/artifacts';
	import { getChatById } from '$lib/apis/chats';
	import { canUseArtifacts, config, folders, settings, user } from '$lib/stores';
	import { refreshFolderChatLists } from '$lib/stores/chatList';
	import type { FolderDetails } from '$lib/stores/folderStates';
	import { isSavedChatId } from '$lib/utils/chatId';
	import { copyToClipboard } from '$lib/utils';
	import { injectCsp } from '$lib/utils/csp';

	import Icon from './FileNav/Icon.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import SvgPanZoom from '../common/SVGPanZoom.svelte';

	export let overlay = false;
	export let previews: Readable<{ type: string; content: string }[]>;
	/** The code block to show; a new object selects it again. */
	export let selection: { code: string } | null = null;
	export let chatId = '';

	let contents: { type: string; content: string }[] = [];
	let selectedContentIdx = 0;
	let appliedSelection: typeof selection = null;

	const updateContents = (next: { type: string; content: string }[]) => {
		if (next.length === 0) selectedContentIdx = 0;
		else if (next.length > contents.length) selectedContentIdx = next.length - 1;
		else if (selectedContentIdx > next.length - 1) selectedContentIdx = next.length - 1;
		return next;
	};
	$: contents = updateContents($previews ?? []);
	$: if (selection && selection !== appliedSelection && contents.length > 0) {
		appliedSelection = selection;
		const codeIdx = contents.findIndex((content) => content.content.includes(selection.code));
		if (codeIdx !== -1) selectedContentIdx = codeIdx;
	}

	let copied = false;
	let iframeElement: HTMLIFrameElement;

	function navigateContent(direction: 'prev' | 'next') {
		selectedContentIdx =
			direction === 'prev'
				? Math.max(selectedContentIdx - 1, 0)
				: Math.min(selectedContentIdx + 1, contents.length - 1);
	}

	const iframeLoadHandler = () => {
		iframeElement.contentWindow.addEventListener(
			'click',
			function (e) {
				const target = e.target.closest('a');
				if (target && target.href) {
					e.preventDefault();
					const url = new URL(target.href, iframeElement.baseURI);
					if (url.origin === window.location.origin) {
						iframeElement.contentWindow.history.pushState(
							null,
							'',
							url.pathname + url.search + url.hash
						);
					} else {
						console.info('External navigation blocked:', url.href);
					}
				}
			},
			true
		);

		// Cancel drag when hovering over iframe
		iframeElement.contentWindow.addEventListener('mouseenter', function (e) {
			e.preventDefault();
			iframeElement.contentWindow.addEventListener('dragstart', (event) => {
				event.preventDefault();
			});
		});
	};

	const showFullScreen = () => {
		if (iframeElement.requestFullscreen) {
			iframeElement.requestFullscreen();
		} else if (iframeElement.webkitRequestFullscreen) {
			iframeElement.webkitRequestFullscreen();
		} else if (iframeElement.msRequestFullscreen) {
			iframeElement.msRequestFullscreen();
		}
	};

	// A preview lives only in its chat. Saved, it has its own page, versions and data.
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	let saving = false;
	const saveArtifact = async () => {
		if (saving) return;
		saving = true;
		const { content } = contents[selectedContentIdx];
		const title = new DOMParser().parseFromString(content, 'text/html').title.trim();
		try {
			// It joins the chat's folder, when the user may add to it.
			const chat = isSavedChatId(chatId)
				? await getChatById(getAccessToken(), chatId).catch(() => null)
				: null;
			const folder = ($folders as FolderDetails[]).find(
				(item) => item.id === chat?.folder_id && (item.user_id === $user?.id || item.write_access)
			);
			const artifact = await createArtifact(getAccessToken(), {
				title: title || $i18n.t('Untitled artifact'),
				operations: [{ op: 'put', path: 'index.html', content: content.trim() }],
				folder_id: folder?.id
			});
			if (folder) void refreshFolderChatLists(folder.id);
			const href = `/artifacts/${artifact.id}`;
			if (appLayout?.openPageTab) appLayout.openPageTab({ href, label: artifact.title });
			else goto(href);
		} catch (e) {
			toast.error(`${e}`);
		} finally {
			saving = false;
		}
	};

	const downloadPreview = () => {
		const isSvg = contents[selectedContentIdx].type === 'svg';
		const blob = new Blob([contents[selectedContentIdx].content], {
			type: isSvg ? 'image/svg+xml' : 'text/html'
		});
		const url = URL.createObjectURL(blob);
		const a = document.createElement('a');
		a.href = url;
		a.download = `preview-${chatId}-${selectedContentIdx}.${isSvg ? 'svg' : 'html'}`;
		document.body.appendChild(a);
		a.click();
		document.body.removeChild(a);
		URL.revokeObjectURL(url);
	};
</script>

<div class="w-full h-full relative flex flex-col">
	<div class="w-full min-h-0 flex flex-col flex-1 relative">
		{#if contents.length > 0}
			<div
				class="pointer-events-auto z-20 shrink-0 flex items-center justify-between gap-2 px-2 pb-1.5"
			>
				<div class="flex min-w-0 items-center gap-0.5" dir="ltr">
					<button
						aria-label={$i18n.t('Previous version')}
						class="flex h-5 w-5 shrink-0 items-center justify-center rounded text-base-400 transition-colors duration-100 hover:text-base-600 disabled:text-base-200 dark:text-base-500 dark:hover:text-base-300 dark:disabled:text-base-700"
						on:click={() => navigateContent('prev')}
						disabled={selectedContentIdx === 0}
						><Icon name="chevron-left" class="size-2.75" strokeWidth={1.5} /></button
					>
					<span class="truncate text-xs text-base-500 dark:text-base-400">
						{$i18n.t('Version {{selectedVersion}} of {{totalVersions}}', {
							selectedVersion: selectedContentIdx + 1,
							totalVersions: contents.length
						})}
					</span>
					<button
						aria-label={$i18n.t('Next version')}
						class="flex h-5 w-5 shrink-0 items-center justify-center rounded text-base-400 transition-colors duration-100 hover:text-base-600 disabled:text-base-200 dark:text-base-500 dark:hover:text-base-300 dark:disabled:text-base-700"
						on:click={() => navigateContent('next')}
						disabled={selectedContentIdx === contents.length - 1}
						><Icon name="chevron-right" class="size-2.75" strokeWidth={1.5} /></button
					>
				</div>
				<div class="flex shrink-0 items-center gap-0.5">
					{#if $canUseArtifacts && contents[selectedContentIdx].type === 'iframe'}
						<button
							type="button"
							class="px-1 text-xs text-base-400 transition-colors duration-100 hover:text-base-600 disabled:opacity-50 dark:text-base-500 dark:hover:text-base-300"
							disabled={saving}
							on:click={saveArtifact}>{$i18n.t('Save')}</button
						>
					{/if}
					<Tooltip content={copied ? $i18n.t('Copied') : $i18n.t('Copy')}>
						<button
							aria-label={copied ? $i18n.t('Copied') : $i18n.t('Copy')}
							class="flex h-5 w-5 items-center justify-center rounded text-base-400 transition-colors duration-100 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
							on:click={() => {
								copyToClipboard(contents[selectedContentIdx].content);
								copied = true;
								setTimeout(() => {
									copied = false;
								}, 2000);
							}}
							><Icon name={copied ? 'check' : 'copy'} class="size-2.75" strokeWidth={1.4} /></button
						>
					</Tooltip>
					<Tooltip content={$i18n.t('Download')}>
						<button
							aria-label={$i18n.t('Download')}
							class="flex h-5 w-5 items-center justify-center rounded text-base-400 transition-colors duration-100 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
							on:click={downloadPreview}
							><Icon name="download" class="size-2.75" strokeWidth={1.4} /></button
						>
					</Tooltip>
					{#if contents[selectedContentIdx].type === 'iframe'}
						<Tooltip content={$i18n.t('Open in full screen')}>
							<button
								aria-label={$i18n.t('Open in full screen')}
								class="flex h-5 w-5 items-center justify-center rounded text-base-400 transition-colors duration-100 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
								on:click={showFullScreen}
								><Icon name="expand" class="size-2.75" strokeWidth={1.4} /></button
							>
						</Tooltip>
					{/if}
				</div>
			</div>
		{/if}

		{#if overlay}
			<div class=" absolute top-0 start-0 end-0 bottom-0 z-10"></div>
		{/if}

		<div class="flex-1 w-full min-h-0 bg-base-0 dark:bg-base-850">
			<div class=" h-full flex flex-col">
				{#if contents.length > 0}
					<div class="max-w-full w-full h-full">
						{#if contents[selectedContentIdx].type === 'iframe'}
							<iframe
								bind:this={iframeElement}
								title={$i18n.t('Content')}
								srcdoc={injectCsp(
									contents[selectedContentIdx].content,
									$config?.ui?.iframe_csp ?? ''
								)}
								class="w-full border-0 h-full rounded-none"
								sandbox="{($settings?.iframeSandboxAllowScripts ?? true)
									? 'allow-scripts'
									: ''}{($settings?.iframeSandboxAllowDownloads ?? true)
									? ' allow-downloads'
									: ''}{($settings?.iframeSandboxAllowForms ?? true)
									? ' allow-forms'
									: ''}{($settings?.iframeSandboxAllowSameOrigin ?? false)
									? ' allow-same-origin'
									: ''}"
								on:load={iframeLoadHandler}
							></iframe>
						{:else if contents[selectedContentIdx].type === 'svg'}
							<SvgPanZoom
								className=" w-full h-full max-h-full overflow-hidden"
								svg={contents[selectedContentIdx].content}
							/>
						{/if}
					</div>
				{:else}
					<div class="m-auto p-6 text-center font-normal text-xs text-base-900 dark:text-base-0">
						{$i18n.t('No HTML, CSS, or JavaScript content found.')}
					</div>
				{/if}
			</div>
		</div>
	</div>
</div>
