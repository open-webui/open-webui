<script lang="ts">
	import { getContext, setContext, type ComponentType, type SvelteComponent } from 'svelte';
	import { writable } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { canUseArtifacts, canUseCanvas, config, user, WEBUI_NAME } from '$lib/stores';
	import { decodeString } from '$lib/utils';
	import { type PageContext } from '$lib/utils/page';
	import { pageTabKey } from './tabs';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Workspace from '$lib/components/workspace/Workspace.svelte';
	import Library from '$lib/components/library/Library.svelte';
	import AutomationsLayout from '$lib/components/automations/AutomationsLayout.svelte';
	import Playground from '$lib/components/playground/Playground.svelte';

	export let href: string;
	export let active = false;
	const visible = writable(active);
	$: visible.set(active);
	export let onNavigate: (href: string, replace: boolean) => Promise<void>;
	export let onTitleChange: (title: string) => void;
	export let actions: import('svelte').Snippet | undefined = undefined;
	export let titleEditor: import('svelte').Snippet | undefined = undefined;
	let rename: (() => void) | undefined;
	export const startRename = () => rename?.();
	const i18n = getContext<any>('i18n');
	const url = writable(new URL(href, location.origin));
	$: url.set(new URL(href, location.origin));
	const beforeLeave: PageContext['beforeLeave'] = new Set();
	export async function requestClose() {
		for (const callback of beforeLeave) if ((await callback()) === false) return false;
		return true;
	}
	const beforeAttach: PageContext['beforeAttach'] = new Set();
	export async function savePending() {
		for (const callback of beforeAttach) await callback();
	}
	async function navigate(target: string | URL, options?: Parameters<typeof goto>[1]) {
		const next = new URL(target, $url);
		if (next.origin !== location.origin || !pageTabKey(next)) return goto(next, options);
		if (next.href === $url.href) return;
		return onNavigate(next.pathname + next.search + next.hash, !!options?.replaceState);
	}
	setContext<PageContext>('page', {
		url,
		active: visible,
		goto: navigate,
		beforeLeave,
		beforeAttach,
		setActions: (snippet) => (actions = snippet),
		setTitleEditor: (snippet) => (titleEditor = snippet),
		setRename: (handler) => (rename = handler),
		setTitle: (title) => {
			for (const brand of [$WEBUI_NAME, 'Open WebUI']) {
				for (const separator of [' / ', ' · ']) {
					if (title.endsWith(separator + brand))
						title = title.slice(0, -(separator + brand).length);
				}
			}
			onTitleChange(title);
		}
	});
	function followLink(event: MouseEvent) {
		if (
			event.defaultPrevented ||
			event.button ||
			event.metaKey ||
			event.ctrlKey ||
			event.shiftKey ||
			event.altKey
		)
			return;
		const link = (event.target as Element).closest<HTMLAnchorElement>('a[href]');
		if (!link || link.target || link.hasAttribute('download')) return;
		const next = new URL(link.href);
		if (next.origin !== location.origin || !pageTabKey(next)) return;
		event.preventDefault();
		void navigate(next);
	}
	const pages: Record<string, () => Promise<{ default: ComponentType<SvelteComponent<any>> }>> = {
		'/channels/:id': () => import('$lib/components/channel/Channel.svelte'),
		'/channels/:id/encrypted': () => import('$lib/components/channel/EncryptedChannel.svelte'),
		'/notes': () => import('$lib/components/library/LibraryRedirect.svelte'),
		'/library': () => import('$lib/components/library/LibraryRedirect.svelte'),
		'/library/notes': () => import('$lib/components/notes/NotesPage.svelte'),
		'/library/canvases': () => import('$lib/components/canvas/Canvases.svelte'),
		'/library/artifacts': () => import('$lib/components/artifacts/Artifacts.svelte'),
		'/notes/new': () => import('$lib/components/notes/CreateNote.svelte'),
		'/notes/:id': () => import('$lib/components/notes/NoteEditor.svelte'),
		'/tasks': () => import('$lib/components/tasks/MyTasks.svelte'),
		'/canvases': () => import('$lib/components/library/LibraryRedirect.svelte'),
		'/canvases/:id': () => import('$lib/components/canvas/CanvasEditor.svelte'),
		'/artifacts': () => import('$lib/components/library/LibraryRedirect.svelte'),
		'/artifacts/:id': () => import('$lib/components/artifacts/Artifact.svelte'),
		'/tasks/:id': () => import('$lib/components/tasks/Task.svelte'),
		'/automations': () => import('$lib/components/automations/Automations.svelte'),
		'/automations/folders/:id': () =>
			import('$lib/components/automations/FolderAutomationsPage.svelte'),
		'/automations/:id': () => import('$lib/components/automations/Automation.svelte'),
		'/calendar': () => import('$lib/components/calendar/Calendar.svelte'),
		'/workspace': () => import('$lib/components/workspace/WorkspaceRedirect.svelte'),
		'/workspace/models': () => import('$lib/components/workspace/Models.svelte'),
		'/workspace/models/create': () => import('$lib/components/workspace/Models/CreateModel.svelte'),
		'/workspace/models/edit': () => import('$lib/components/workspace/Models/EditModel.svelte'),
		'/workspace/knowledge': () => import('$lib/components/workspace/Knowledge.svelte'),
		'/workspace/knowledge/create': () => import('$lib/components/workspace/Knowledge.svelte'),
		'/workspace/knowledge/:id': () =>
			import('$lib/components/workspace/Knowledge/KnowledgeBase.svelte'),
		'/workspace/prompts': () => import('$lib/components/workspace/Prompts.svelte'),
		'/workspace/prompts/create': () => import('$lib/components/workspace/Prompts.svelte'),
		'/workspace/prompts/:id': () => import('$lib/components/workspace/Prompts/EditPrompt.svelte'),
		'/workspace/tools': () => import('$lib/components/workspace/Tools.svelte'),
		'/workspace/tools/create': () => import('$lib/components/workspace/Tools/CreateTool.svelte'),
		'/workspace/tools/edit': () => import('$lib/components/workspace/Tools/EditTool.svelte'),
		'/workspace/skills': () => import('$lib/components/workspace/Skills.svelte'),
		'/workspace/skills/create': () => import('$lib/components/workspace/Skills/CreateSkill.svelte'),
		'/workspace/skills/edit': () => import('$lib/components/workspace/Skills/EditSkill.svelte'),
		'/playground': () => import('$lib/components/playground/Chat.svelte'),
		'/playground/completions': () => import('$lib/components/playground/Completions.svelte'),
		'/playground/images': () => import('$lib/components/playground/Images.svelte')
	};
	$: path = $url.pathname.replace(/\/$/, '');
	$: parts = path.split('/');
	$: inFolder = parts[1] === 'automations' && parts[2] === 'folders';
	$: id = decodeString(parts[1] === 'workspace' || inFolder ? (parts[3] ?? '') : (parts[2] ?? ''));
	$: route =
		path in pages
			? path
			: parts[1] === 'workspace'
				? `/workspace/${parts[2]}/:id`
				: inFolder
					? '/automations/folders/:id'
					: `/${parts[1]}/:id${parts[3] === 'encrypted' ? '/encrypted' : ''}`;
	$: key = pageTabKey($url);
	$: props = route.includes(':id')
		? { id }
		: parts[1] === 'workspace' &&
			  parts[3] === 'create' &&
			  ['knowledge', 'prompts'].includes(parts[2])
			? { showCreateOnMount: true, createModalCloseHref: `/workspace/${parts[2]}` }
			: {};
	$: component = key && pages[route as keyof typeof pages]?.();
	$: allowed =
		(parts[1] !== 'notes' ||
			($config?.features?.enable_notes &&
				($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true)))) &&
		(parts[1] !== 'canvases' || $canUseCanvas) &&
		(parts[1] !== 'artifacts' || $canUseArtifacts) &&
		(parts[1] !== 'library' ||
			$canUseCanvas ||
			$canUseArtifacts ||
			($config?.features?.enable_notes &&
				($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true)))) &&
		(parts[1] !== 'tasks' ||
			($config?.features?.enable_tasks &&
				($config?.features?.enable_folders ?? true) &&
				($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true)))) &&
		(parts[1] !== 'automations' ||
			($config?.features?.enable_automations &&
				($user?.role === 'admin' || $user?.permissions?.features?.automations))) &&
		(parts[1] !== 'calendar' ||
			($config?.features?.enable_calendar &&
				($user?.role === 'admin' || $user?.permissions?.features?.calendar))) &&
		(parts[1] !== 'channels' ||
			($config?.features?.enable_channels &&
				($user?.role === 'admin' || ($user?.permissions?.features?.channels ?? true)))) &&
		(parts[1] !== 'playground' || $user?.role === 'admin') &&
		(parts[1] !== 'workspace' ||
			!parts[2] ||
			(($user?.role === 'admin' || $user?.permissions?.workspace?.[parts[2]]) &&
				(parts[2] !== 'tools' || $config?.features?.enable_tools)));
</script>

{#snippet content()}
	{#key key}
		{#await component}
			<div class="flex h-full items-center justify-center"><Spinner className="size-5" /></div>
		{:then module}
			{#if module}
				<svelte:component this={module.default} {...props} />
			{:else}
				<div class="p-4">{$i18n.t('Not found')}</div>
			{/if}
		{:catch error}
			<div class="p-4">{String(error)}</div>
		{/await}
	{/key}
{/snippet}

<!-- A page keeps files dropped on it (a knowledge base or skill uploads them); the chat composer doesn't. -->
<!-- svelte-ignore a11y_no_static_element_interactions a11y_click_events_have_key_events -->
<div class="h-full min-h-0 min-w-0 overflow-auto" data-file-drop-target on:click={followLink}>
	<div class="sr-only" aria-live="polite" aria-atomic="true">
		{#await component catch error}{String(error)}{/await}
	</div>

	{#if !allowed}
		<div class="p-4 text-sm">{$i18n.t('You do not have permission to access this resource.')}</div>
	{:else if parts[1] === 'library'}
		<Library>{@render content()}</Library>
	{:else if parts[1] === 'workspace'}
		<Workspace>{@render content()}</Workspace>
	{:else if parts[1] === 'automations'}
		<AutomationsLayout>{@render content()}</AutomationsLayout>
	{:else if parts[1] === 'playground'}
		<Playground>{@render content()}</Playground>
	{:else}
		{@render content()}
	{/if}
</div>
