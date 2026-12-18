<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type { LibraryContext } from '$lib/types';
	import { getPageContext } from '$lib/utils/page';
	const { goto, url: pageUrl, tab: pageTab } = getPageContext();

	import { onMount, getContext, setContext } from 'svelte';
	import { writable, type Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import {
		WEBUI_NAME,
		canUseArtifacts,
		canUseCanvas,
		config,
		showSidebar,
		user,
		mobile,
		settings
	} from '$lib/stores';

	import { searchNotes } from '$lib/apis/notes';
	import { searchCanvases } from '$lib/apis/canvases';
	import { searchArtifacts } from '$lib/apis/artifacts';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Sidebar from '$lib/components/icons/Sidebar.svelte';
	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import { formatNumber } from '$lib/utils';

	const i18n = getContext<Writable<i18nType>>('i18n');

	// Notes, Canvas and Artifacts share one page, as the Workspace sections do: a tab row with counts above each list.
	const libraryCounts: LibraryContext['libraryCounts'] = writable({
		notes: null,
		canvases: null,
		artifacts: null
	});
	setContext<LibraryContext>('library', { libraryCounts });

	$: canViewNotes =
		($config?.features?.enable_notes ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true));

	let loaded = false;
	$: activeSection = $pageUrl.pathname.split('/')[2] ?? '';

	$: allowed =
		(activeSection !== 'notes' || canViewNotes) &&
		(activeSection !== 'canvases' || $canUseCanvas) &&
		(activeSection !== 'artifacts' || $canUseArtifacts);

	$: if (loaded && $pageUrl.pathname.startsWith('/library')) {
		if (allowed) loadLibraryCounts();
		else goto('/', { replaceState: true });
	}

	const loadLibraryCounts = async () => {
		const [notes, canvases, artifacts] = await Promise.all([
			canViewNotes
				? searchNotes(getAccessToken(), null, null, null, null, 1).catch(() => null)
				: null,
			$canUseCanvas ? searchCanvases(getAccessToken(), { page: 1 }).catch(() => null) : null,
			$canUseArtifacts ? searchArtifacts(getAccessToken(), { page: 1 }).catch(() => null) : null
		]);
		libraryCounts.set({
			notes: notes?.total ?? null,
			canvases: canvases?.total ?? null,
			artifacts: artifacts?.total ?? null
		});
	};

	onMount(() => {
		loaded = true;
	});

	$: sections = [
		...(canViewNotes
			? [{ id: 'notes', label: $i18n.t('Notes'), count: $libraryCounts.notes }]
			: []),
		...($canUseCanvas
			? [{ id: 'canvases', label: $i18n.t('Canvas'), count: $libraryCounts.canvases }]
			: []),
		...($canUseArtifacts
			? [{ id: 'artifacts', label: $i18n.t('Artifacts'), count: $libraryCounts.artifacts }]
			: [])
	];
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Library') + ' / ' + $WEBUI_NAME} />

{#if loaded && allowed}
	<div
		class="flex flex-1 min-w-0 w-full h-full max-h-full transition-width duration-200 ease-in-out {$showSidebar &&
		!pageTab
			? 'md:max-w-[calc(100%-var(--sidebar-width))]'
			: ''} max-w-full"
	>
		<div class="flex h-full min-w-0 flex-1 flex-col">
			<nav class="px-1.5 pb-0.5 md:px-2.5 drag-region select-none">
				<div class="flex items-center gap-0.5 md:gap-1">
					{#if $mobile && !pageTab}
						<div class="{$showSidebar ? 'md:hidden' : ''} self-center flex flex-none items-center">
							<Tooltip
								content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
								interactive={true}
							>
								<button
									id="sidebar-toggle-button"
									class="cursor-pointer flex rounded-lg hover:bg-base-100 dark:hover:bg-base-850 transition"
									aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
									on:click={() => showSidebar.set(!$showSidebar)}
								>
									<div class="self-center p-1.5">
										<Sidebar className="size-4" />
									</div>
								</button>
							</Tooltip>
						</div>
					{/if}

					<div
						class="flex min-w-0 me-1.5 items-center gap-0.5 md:gap-1 scrollbar-none overflow-x-auto w-fit text-center text-sm font-normal bg-transparent py-1 touch-auto pointer-events-auto"
					>
						{#each sections as section (section.id)}
							<a
								draggable="false"
								data-sveltekit-keepfocus
								aria-current={activeSection === section.id ? 'page' : null}
								class="min-w-fit px-1 text-sm inline-flex items-center gap-1 {activeSection ===
								section.id
									? 'text-base-900 dark:text-base-100'
									: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
								href="/library/{section.id}"
							>
								<span>{section.label}</span>
								<span class="text-sm {($settings?.highContrastMode ?? false) ? '' : 'opacity-60'}">
									{formatNumber(section.count ?? 0)}
								</span>
							</a>
						{/each}
					</div>
				</div>
			</nav>

			<div class="pb-1 px-3 flex-1 min-w-0 max-h-full overflow-y-auto overflow-x-hidden">
				<slot />
			</div>
		</div>
	</div>
{/if}

<style>
	:global(html.high-contrast) a[aria-current='page'] {
		text-decoration-line: underline;
		text-decoration-thickness: 2px;
		text-underline-offset: 3px;
	}
</style>
