<script lang="ts">
	import { getPageContext } from '$lib/utils/page';
	const { url: pageUrl, tab: pageTab } = getPageContext();

	import { getContext } from 'svelte';
	import { WEBUI_NAME, showSidebar, mobile } from '$lib/stores';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Sidebar from '$lib/components/icons/Sidebar.svelte';

	const i18n = getContext('i18n');
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Playground') + ' / ' + $WEBUI_NAME} />

<div
	class="flex flex-col w-full h-full max-h-full transition-width duration-200 ease-in-out {$showSidebar &&
	!pageTab
		? 'md:max-w-[calc(100%-var(--sidebar-width))]'
		: ''} max-w-full"
>
	<nav class="pb-1 px-1.5 md:px-2.5 drag-region select-none">
		<div class="flex items-center gap-0.5 md:gap-1">
			{#if $mobile && !pageTab}
				<div class="{$showSidebar ? 'md:hidden' : ''} self-center flex flex-none items-center">
					<Tooltip
						content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
						interactive={true}
					>
						<button
							id="sidebar-toggle-button"
							class=" cursor-pointer flex rounded-lg hover:bg-base-100 dark:hover:bg-base-850 transition cursor-"
							aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
							on:click={() => {
								showSidebar.set(!$showSidebar);
							}}
						>
							<div class=" self-center p-1.5">
								<Sidebar className="size-4" />
							</div>
						</button>
					</Tooltip>
				</div>
			{/if}

			<div class="flex w-full items-center">
				<div
					class="flex min-w-0 items-center gap-0.5 md:gap-1 scrollbar-none overflow-x-auto w-fit text-center text-sm font-normal bg-transparent py-1 touch-auto pointer-events-auto"
				>
					<a
						draggable="false"
						class="min-w-fit px-1 text-sm {['/playground', '/playground/'].includes(
							$pageUrl.pathname
						)
							? ''
							: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
						href="/playground"
						aria-current={['/playground', '/playground/'].includes($pageUrl.pathname)
							? 'page'
							: undefined}>{$i18n.t('Chat')}</a
					>

					<!-- <a
						class="min-w-fit p-1.5 {$pageUrl.pathname.includes('/playground/notes')
							? ''
							: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition"
						href="/playground/notes">{$i18n.t('Notes')}</a
					> -->

					<a
						draggable="false"
						class="min-w-fit px-1 text-sm {$pageUrl.pathname.includes('/playground/completions')
							? ''
							: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
						href="/playground/completions"
						aria-current={$pageUrl.pathname.includes('/playground/completions')
							? 'page'
							: undefined}>{$i18n.t('Completions')}</a
					>

					<a
						draggable="false"
						class="min-w-fit px-1 text-sm {$pageUrl.pathname.includes('/playground/images')
							? ''
							: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
						href="/playground/images"
						aria-current={$pageUrl.pathname.includes('/playground/images') ? 'page' : undefined}
						>{$i18n.t('Images')}</a
					>
				</div>
			</div>
		</div>
	</nav>

	<div class=" flex-1 max-h-full overflow-y-auto">
		<slot />
	</div>
</div>
