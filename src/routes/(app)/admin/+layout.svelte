<script lang="ts">
	import { onMount, getContext } from 'svelte';
	import { goto } from '$app/navigation';

	import { WEBUI_NAME, config, mobile, showSettings, showSidebar, user } from '$lib/stores';
	import { page } from '$app/stores';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	import Sidebar from '$lib/components/icons/Sidebar.svelte';

	const i18n = getContext('i18n');

	let loaded = false;

	onMount(async () => {
		if ($user?.role !== 'admin') {
			await goto('/', { replaceState: true });
		} else if (
			!$config?.features?.enable_functions &&
			$page.url.pathname.includes('/admin/functions')
		) {
			await goto('/admin', { replaceState: true });
		}
		loaded = true;
	});
</script>

<svelte:head>
	<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	<title>
		{$i18n.t('Admin Panel')} / {$WEBUI_NAME}
	</title>
</svelte:head>

{#if loaded}
	<div
		class=" flex flex-col h-screen max-h-[100dvh] flex-1 min-w-0 transition-width duration-200 ease-in-out {$showSidebar
			? 'md:max-w-[calc(100%-var(--sidebar-width))]'
			: 'md:max-w-[calc(100%-42px)]'}  w-full max-w-full"
	>
		<nav class="pb-1 px-1.5 pt-1.5 md:px-2.5 md:pt-2 drag-region select-none">
			<div class=" flex items-center gap-0.5 md:gap-1">
				{#if $mobile}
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
						class="flex min-w-0 mr-1.5 items-center gap-0.5 md:gap-1 scrollbar-none overflow-x-auto w-fit text-center text-sm font-normal bg-transparent py-1 touch-auto pointer-events-auto"
					>
						<a
							draggable="false"
							aria-current={$page.url.pathname.includes('/admin/users') ? 'page' : null}
							class="min-w-fit px-1 text-sm {$page.url.pathname.includes('/admin/users')
								? ''
								: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
							href="/admin">{$i18n.t('Users')}</a
						>

						<a
							draggable="false"
							aria-current={$page.url.pathname.includes('/admin/evaluations') ? 'page' : null}
							class="min-w-fit px-1 text-sm {$page.url.pathname.includes('/admin/evaluations')
								? ''
								: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
							href="/admin/evaluations">{$i18n.t('Evaluations')}</a
						>

						{#if $config?.features?.enable_functions}
							<a
								draggable="false"
								aria-current={$page.url.pathname.includes('/admin/functions') ? 'page' : null}
								class="min-w-fit px-1 text-sm {$page.url.pathname.includes('/admin/functions')
									? ''
									: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
								href="/admin/functions">{$i18n.t('Functions')}</a
							>
						{/if}

						<a
							draggable="false"
							aria-current={$page.url.pathname.includes('/admin/settings') ? 'page' : null}
							class="min-w-fit px-1 text-sm {$page.url.pathname.includes('/admin/settings')
								? ''
								: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'} transition select-none"
							href="/admin/settings"
							on:click={(event) => {
								event.preventDefault();
								showSettings.set('admin:general');
							}}>{$i18n.t('Settings')}</a
						>
					</div>
				</div>
			</div>
		</nav>

		<div class="  pb-1 flex-1 min-w-0 max-h-full overflow-y-auto overflow-x-hidden">
			<slot />
		</div>
	</div>
{/if}
