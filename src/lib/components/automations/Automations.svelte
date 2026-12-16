<script lang="ts">
	import { withListFocus } from '$lib/utils/listFocus';
	import { getPageContext } from '$lib/utils/page';
	import { goto as gotoApp } from '$app/navigation';
	const { goto, active, tab: pageTab } = getPageContext();

	import { formatTrigger } from '$lib/utils/schedule';
	import { onMount, onDestroy, getContext } from 'svelte';

	import dayjs from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import { toast } from 'svelte-sonner';
	import { closePageTabs } from '$lib/stores/chatViewStates';

	import {
		WEBUI_NAME,
		user,
		config,
		channels,
		folders,
		mobile,
		showSidebar,
		newChatPrompt
	} from '$lib/stores';
	import { getFolders, getWritableSharedFolders } from '$lib/apis/folders';
	import { getChannels } from '$lib/apis/channels';

	import {
		createAutomation,
		getAutomationItems,
		getAutomationOwners,
		toggleAutomationById,
		runAutomationById,
		deleteAutomationById,
		getRunVariables,
		startsNew,
		type AutomationForm,
		type AutomationResponse
	} from '$lib/apis/automations';
	import type i18nType from '$lib/i18n';
	// @ts-ignore file-saver ships without local typings in this repo.
	import fileSaver from 'file-saver';

	import AutomationModal from '$lib/components/AutomationModal.svelte';
	import InputVariablesModal from '$lib/components/chat/MessageInput/InputVariablesModal.svelte';
	import AutomationMenu from '$lib/components/automations/AutomationMenu.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import CheckCircle from '$lib/components/icons/CheckCircle.svelte';
	import Minus from '$lib/components/icons/Minus.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import FilterMenu, { ownerSection } from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import ChatParticipants from '$lib/components/common/ChatParticipants.svelte';

	dayjs.extend(relativeTime);

	const { saveAs } = fileSaver;

	let listElement: HTMLElement;
	const i18n: typeof i18nType = getContext('i18n');

	let loaded = false;
	let automations: AutomationResponse[] | null = null;
	let total: number | null = null;
	let loading = false;

	let showCreateModal = false;
	let cloneFrom: AutomationResponse | null = null;

	let showDeleteConfirm = false;
	let shiftKey = false;
	let deleteTarget: AutomationResponse | null = null;
	let openAutomationMenuId: string | null = null;

	let query = '';
	let searchInput: HTMLInputElement;
	let statusFilter = 'all';
	let ownerFilter: 'all' | 'mine' | 'shared' = 'all';
	let owners: { id: string; name: string }[] = [];
	let selectedOwners: string[] = [];
	let filterMenu: FilterMenu;
	// The same filter menu and chips as the workspace lists; '' is "All" there.
	$: filterSections = [
		{
			label: $i18n.t('Show'),
			icon: 'eye',
			value: ownerFilter === 'all' ? '' : ownerFilter,
			items: [
				{ value: 'mine', label: $i18n.t('Created by you') },
				{ value: 'shared', label: $i18n.t('Shared with you') }
			],
			onChange: (value: string) => {
				ownerFilter = (value || 'all') as typeof ownerFilter;
				// Yours are all yours, so Owner has nothing to pick.
				if (ownerFilter === 'mine') selectedOwners = [];
				page = 1;
			}
		},
		...(ownerFilter === 'mine'
			? []
			: [
					ownerSection(
						$i18n,
						owners,
						selectedOwners,
						ownerFilter === 'shared' ? $user?.id : undefined,
						(value) => {
							selectedOwners = value;
							page = 1;
						}
					)
				]),
		{
			label: $i18n.t('Status'),
			icon: 'play',
			value: statusFilter === 'all' ? '' : statusFilter,
			items: [
				{ value: 'active', label: $i18n.t('Active') },
				{ value: 'paused', label: $i18n.t('Paused') }
			],
			onChange: (value: string) => {
				statusFilter = value || 'all';
				page = 1;
			}
		}
	];
	// Sharing and deleting are the owner's or an admin's.
	const canShare = (automation: AutomationResponse) =>
		automation.user_id === $user?.id || $user?.role === 'admin';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;

	let page = 1;
	let importFiles: FileList | null = null;
	let automationsImportInputElement: HTMLInputElement;
	let foldersLoaded = false;
	let channelsLoaded = false;

	const newAutomationHandler = () => {
		cloneFrom = null;
		showCreateModal = true;
	};

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

	const handleSearchInput = () => {
		if (!loaded) return;

		loading = true;
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			if (page !== 1) {
				page = 1;
			} else {
				getAutomationList();
			}
		}, 300);
	};

	// Immediate response to page/filter changes (gate behind loaded)
	$: if (loaded && $active && page && statusFilter !== undefined && ownerFilter && selectedOwners) {
		getAutomationList();
	}

	$: if (!showCreateModal) {
		cloneFrom = null;
	}

	const getAutomationList = async () => {
		if (!loaded) return;

		loading = true;
		try {
			const res = await getAutomationItems(
				localStorage.token,
				query,
				statusFilter,
				page,
				null,
				ownerFilter,
				selectedOwners
			).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			if (res) {
				automations = res.items;
				total = res.total;
				// Not awaited, so the list's spinner doesn't wait on it.
				getAutomationOwners(localStorage.token)
					.then((res) => (owners = res ?? owners))
					.catch(() => {});
			}
		} catch (err) {
			console.error(err);
		} finally {
			loading = false;
		}
	};

	const ensureFolders = async () => {
		if (foldersLoaded || ($folders ?? []).length > 0) return;
		const res = await getFolders(localStorage.token).catch(() => null);
		if (res) folders.set(res);
		foldersLoaded = true;
	};

	const ensureChannels = async () => {
		if (channelsLoaded || ($channels ?? []).length > 0) return;
		const res = await getChannels(localStorage.token).catch(() => null);
		if (res) channels.set(res);
		channelsLoaded = true;
	};

	const toggleHandler = async (automation: AutomationResponse) => {
		const res = await toggleAutomationById(localStorage.token, automation.id).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		if (res) {
			automations = (automations ?? []).map((a) => (a.id === res.id ? res : a));
		}
	};

	const bulkToggleHandler = async (enable: boolean) => {
		const allAutomations = await getAllAutomations(query, statusFilter).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		if (!allAutomations) return;

		// Shared automations you can only view are left as they are.
		const targets = allAutomations.filter(
			(a) => a.is_active !== enable && a.write_access !== false
		);
		if (targets.length === 0) return;

		try {
			await Promise.all(targets.map((a) => toggleAutomationById(localStorage.token, a.id)));
			if (statusFilter !== 'all') page = 1;
			await getAutomationList();
		} catch (err) {
			toast.error(`${err}`);
			await getAutomationList();
		}
	};

	let runTarget: AutomationResponse | null = null;
	let runVariables: Record<string, any> = {};
	let showVariablesModal = false;

	const runNowHandler = async (automation: AutomationResponse) => {
		runVariables = getRunVariables(
			automation.data.action.type === 'prompt' ? automation.data.action.prompt : ''
		);
		if (Object.keys(runVariables).length > 0) {
			runTarget = automation;
			showVariablesModal = true;
			return;
		}
		await run(automation);
	};

	const run = async (automation: AutomationResponse, variables?: Record<string, any>) => {
		const res = await runAutomationById(localStorage.token, automation.id, variables).catch(
			(err) => {
				toast.error(`${err}`);
				return null;
			}
		);
		if (res) {
			toast.success($i18n.t('Automation triggered'));
		}
	};

	const deleteHandler = async (automation: AutomationResponse) => {
		const res = await deleteAutomationById(localStorage.token, automation.id).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		if (res) {
			closePageTabs(`/automations/${automation.id}`);
			toast.success($i18n.t(`Deleted {{name}}`, { name: automation.name }));
		}

		page = 1;
		await getAutomationList();
	};

	const cloneHandler = (automation: AutomationResponse) => {
		cloneFrom = {
			...automation,
			name: `${automation.name} (Clone)`
		};
		showCreateModal = true;
	};

	const formatLastRun = (automation: AutomationResponse): string => {
		return automation.last_run_at
			? dayjs(automation.last_run_at / 1000000)
					.locale($i18n.language)
					.fromNow()
			: $i18n.t('Never');
	};

	const formatDestination = (automation: AutomationResponse): string => {
		if (automation.data.action.target?.type === 'channel') {
			const channel = ($channels ?? []).find(
				(channel) => channel.id === automation.data.action.target?.channel_id
			);
			return channel?.name ? `#${channel.name}` : $i18n.t('Channel');
		}
		if (automation.folder_id) return $i18n.t('Folder');
		return startsNew(automation.data.action.target) ? $i18n.t('New chat') : $i18n.t('Ongoing chat');
	};

	const getAllAutomations = async (query: string | null = null, status = 'all') => {
		let currentPage = 1;
		let allAutomations: AutomationResponse[] = [];
		let totalAutomations = 0;

		do {
			const res = await getAutomationItems(
				localStorage.token,
				query,
				status,
				currentPage,
				null,
				ownerFilter,
				selectedOwners
			);
			const pageItems = res?.items ?? [];
			totalAutomations = res?.total ?? pageItems.length;
			allAutomations = [...allAutomations, ...pageItems];
			currentPage += 1;

			if (pageItems.length === 0) break;
		} while (allAutomations.length < totalAutomations);

		return allAutomations;
	};

	const toAutomationForm = (automation: AutomationResponse): AutomationForm => ({
		name: automation.name,
		folder_id: automation.folder_id,
		data: automation.data,
		meta: automation.meta ?? undefined,
		is_active: automation.is_active
	});

	const exportAutomations = async () => {
		const allAutomations = await getAllAutomations().catch((err) => {
			toast.error(`${err}`);
			return null;
		});

		if (!allAutomations) return;

		const blob = new Blob([JSON.stringify(allAutomations.map(toAutomationForm), null, 2)], {
			type: 'application/json'
		});
		saveAs(blob, `automations-export-${Date.now()}.json`);
	};

	const importAutomations = async (file: File) => {
		const text = await file.text();
		const savedAutomations = JSON.parse(text);
		const automationItems = Array.isArray(savedAutomations)
			? savedAutomations
			: (savedAutomations?.automations ?? []);

		if (!Array.isArray(automationItems)) {
			throw new Error($i18n.t('Invalid JSON format'));
		}

		const [, sharedFolders] = await Promise.all([
			ensureFolders(),
			getWritableSharedFolders(localStorage.token)
		]);
		const validFolderIds = new Set(
			[...($folders ?? []), ...sharedFolders].map((folder) => folder.id)
		);

		for (const automation of automationItems) {
			await createAutomation(localStorage.token, {
				name: automation.name,
				folder_id: validFolderIds.has(automation.folder_id) ? automation.folder_id : null,
				data: automation.data,
				meta: automation.meta ?? undefined,
				is_active: automation.is_active ?? true
			});
		}

		page = 1;
		await getAutomationList();
	};

	onMount(() => {
		if (
			!($config?.features as any)?.enable_automations ||
			($user?.role !== 'admin' && !($user?.permissions?.features?.automations ?? false))
		) {
			goto('/');
			return;
		}

		loaded = true;
		ensureChannels();

		let keyboardFocusedElement: Element | null = null;
		const onFocusIn = (event: FocusEvent) => {
			const target = event.target as Element;
			keyboardFocusedElement = target.matches(':focus-visible:not(input, textarea)')
				? target
				: null;
		};

		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key === 'Shift' && document.activeElement !== keyboardFocusedElement) {
				shiftKey = true;
				openAutomationMenuId = null;
			}
		};

		const onKeyUp = (event: KeyboardEvent) => {
			if (event.key === 'Shift') {
				shiftKey = false;
			}
		};

		const onBlur = () => {
			shiftKey = false;
		};

		window.addEventListener('focusin', onFocusIn);
		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);
		window.addEventListener('blur', onBlur);

		return () => {
			clearTimeout(searchDebounceTimer);

			window.removeEventListener('focusin', onFocusIn);
			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);
			window.removeEventListener('blur', onBlur);
		};
	});

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Automations') + ' / ' + $WEBUI_NAME} />

<DeleteConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete automation?')}
	on:confirm={() => deleteTarget && withListFocus(listElement, deleteTarget, deleteHandler)}
>
	<div class="text-sm text-base-500 truncate">
		{$i18n.t('This will delete')} <span class="font-normal">{deleteTarget?.name}</span>.
	</div>
</DeleteConfirmDialog>

<input
	id="automations-import-input"
	bind:this={automationsImportInputElement}
	bind:files={importFiles}
	type="file"
	accept=".json"
	hidden
	on:change={async () => {
		if (!importFiles || importFiles.length === 0) return;

		try {
			await importAutomations(importFiles[0]);
			toast.success($i18n.t('Imported automations successfully'));
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			importFiles = null;
			automationsImportInputElement.value = '';
		}
	}}
/>

<InputVariablesModal
	bind:show={showVariablesModal}
	variables={runVariables}
	title={runTarget ? $i18n.t('Run {{name}}', { name: runTarget.name }) : undefined}
	onSave={(values) => runTarget && run(runTarget, values)}
/>

<AutomationModal
	bind:show={showCreateModal}
	{cloneFrom}
	on:save={async (e) => {
		await getAutomationList();
		if (e.detail?.id) {
			goto(`/automations/${e.detail.id}`);
		}
	}}
/>

<div bind:this={listElement} class="h-full overflow-y-auto px-2.5 pb-1">
	{#if loaded}
		<div class="space-y-1">
			<div class="flex h-8 items-center gap-1">
				{#if $mobile && !pageTab}
					<div class="{$showSidebar ? 'md:hidden' : ''} flex flex-none items-center">
						<Tooltip content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}>
							<button
								id="sidebar-toggle-button"
								class="flex size-7 items-center justify-center text-base-400 transition"
								aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
								on:click={() => {
									showSidebar.set(!$showSidebar);
								}}
								type="button"
							>
								<SidebarIcon className="size-4" />
							</button>
						</Tooltip>
					</div>
				{/if}

				<div class="sr-only" aria-live="polite" aria-atomic="true">
					{#if (query || statusFilter !== 'all' || ownerFilter !== 'all' || selectedOwners.length) && automations !== null && !loading}
						{(total ?? automations.length === 0)
							? $i18n.t('No results found')
							: (total ?? automations.length === 1)
								? $i18n.t('1 item')
								: $i18n.t('{{count}} items', { count: total ?? automations.length })}
					{/if}
				</div>
				<label
					class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
				>
					<Icon name="search" class="size-3.5 shrink-0" />
					<input
						bind:this={searchInput}
						class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
						data-focus-fallback
						bind:value={query}
						on:input={handleSearchInput}
						on:keydown={(event) => {
							if (event.isComposing || event.keyCode === 229) return;
							if (event.key === 'Escape' && query) {
								query = '';
								handleSearchInput();
							}
						}}
						aria-label={$i18n.t('Search Automations')}
						placeholder={$i18n.t('Search Automations')}
						maxlength="500"
					/>
					{#if query}
						<button
							type="button"
							class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
							aria-label={$i18n.t('Clear search')}
							on:click={() => {
								query = '';
								handleSearchInput();
								searchInput?.focus();
							}}
						>
							<XMark className="size-3" strokeWidth="2" />
						</button>
					{/if}
				</label>

				<div class="flex shrink-0 items-center gap-1">
					<FilterMenu bind:this={filterMenu} sections={filterSections} />

					<Dropdown align="end" closeOnSelect>
						<button
							type="button"
							class={iconButton}
							aria-label={$i18n.t('More')}
							title={$i18n.t('More')}
						>
							<EllipsisHorizontal className="size-3.5" />
						</button>

						<DropdownMenu slot="content" className="w-44">
							<button type="button" on:click={() => bulkToggleHandler(true)}>
								<CheckCircle className="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Enable All')}</span>
							</button>
							<button type="button" on:click={() => bulkToggleHandler(false)}>
								<Minus className="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Disable All')}</span>
							</button>
							<hr class="border-base-50/30 dark:border-base-800/30" />
							<button type="button" on:click={() => automationsImportInputElement?.click()}>
								<Icon name="upload" class="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Import JSON')}</span>
							</button>
							<button type="button" on:click={exportAutomations}>
								<Icon name="download" class="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Export JSON')}</span>
							</button>
						</DropdownMenu>
					</Dropdown>

					<Dropdown align="end" closeOnSelect>
						<button
							type="button"
							class={iconButton}
							aria-label={$i18n.t('New automation')}
							title={$i18n.t('New automation')}
						>
							<Plus className="size-3.5" strokeWidth="2" />
						</button>

						<DropdownMenu slot="content" className="w-44">
							<button
								type="button"
								on:click={async () => {
									newChatPrompt.set(
										$i18n.t(
											'I want to set up an automation. Ask me what it should do and how often it should run, then create it for me.'
										)
									);
									if (pageTab) await goto('/');
									await gotoApp('/');
								}}
							>
								<Icon name="chat-bubble" class="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Create with chat')}</span>
							</button>
							<button type="button" on:click={newAutomationHandler}>
								<Icon name="pencil" class="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Create manually')}</span>
							</button>
						</DropdownMenu>
					</Dropdown>
				</div>
			</div>

			<FilterChips
				sections={filterSections}
				onOpen={() => filterMenu?.open()}
				onClear={() => filterMenu?.focus()}
			/>

			{#if automations === null || loading}
				<div class="flex min-h-[calc(100dvh-13rem)] w-full items-center justify-center">
					<Spinner className="size-5" />
				</div>
			{:else if (automations ?? []).length === 0}
				<div class="flex min-h-[calc(100dvh-13rem)] w-full flex-col items-center justify-center">
					<div class="max-w-sm text-center text-base-900 dark:text-base-100">
						<div class="mb-1.5 text-sm">
							{query || statusFilter !== 'all' || ownerFilter !== 'all' || selectedOwners.length
								? $i18n.t('No results found')
								: $i18n.t('No automations found')}
						</div>
						<div class="text-center text-xs leading-5 text-base-500">
							{query || statusFilter !== 'all' || ownerFilter !== 'all' || selectedOwners.length
								? $i18n.t('Try adjusting your search or filter to find what you are looking for.')
								: $i18n.t('Create scheduled prompts that run automatically on a recurring basis.')}
						</div>
					</div>
				</div>
			{:else}
				<div class="gap-y-0.5 grid my-1">
					<!-- Preserve the former row label for i18n extraction: $i18n.t('Open automation') -->
					{#each automations as automation (automation.id)}
						<div
							role="presentation"
							class="group flex min-h-8 w-full cursor-pointer items-center gap-2 overflow-hidden rounded-xl px-2 py-1 text-start"
							on:click={(e) => {
								if (e.target instanceof Element && e.target.closest('a')) return;
								goto(`/automations/${automation.id}`);
							}}
						>
							<div class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
								<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
									<div class="flex min-w-0 items-center gap-2 overflow-hidden">
										<div class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
											<Tooltip content={automation.name} className="min-w-0" placement="top-start">
												<a
													href={`/automations/${automation.id}`}
													class="focus-ring block truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
													>{automation.name}</a
												>
											</Tooltip>

											<Tooltip
												content={`${formatTrigger(automation.data, $i18n)} · ${formatDestination(automation)}`}
												className="hidden min-w-0 md:block"
											>
												<div
													class="truncate text-[0.6875rem] leading-5 text-base-400 dark:text-base-600"
												>
													{formatTrigger(automation.data, $i18n)} · {formatDestination(automation)}
												</div>
											</Tooltip>
										</div>
									</div>
								</div>
							</div>

							<!-- The owner's avatar beside the last run, like chats in the folder view. -->
							<div class="flex w-28 shrink-0 items-center justify-end gap-2 self-center">
								<div class="hidden shrink-0 md:flex" role="presentation" on:click|stopPropagation>
									<ChatParticipants
										owner={{ id: automation.user_id, name: automation.user?.name ?? null }}
									/>
								</div>

								<Tooltip
									content={automation.last_run_at
										? dayjs(automation.last_run_at / 1000000)
												.locale($i18n.language)
												.format('LLLL')
										: $i18n.t('Never')}
									className="min-w-0"
								>
									<div class="truncate text-[0.6875rem] leading-5 text-base-500 dark:text-base-500">
										{formatLastRun(automation)}
									</div>
								</Tooltip>
							</div>

							<div class="flex shrink-0 flex-row items-center self-center">
								{#if shiftKey && !canShare(automation)}
									<!-- Same space as the delete button, so the columns stay lined up. -->
									<div class="size-6"></div>
								{:else if shiftKey}
									<Tooltip content={$i18n.t('Delete')}>
										<button
											class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
											type="button"
											aria-label={$i18n.t('Delete')}
											on:click={(e) => {
												e.preventDefault();
												e.stopPropagation();
												deleteHandler(automation);
											}}
										>
											<GarbageBin className="size-4" />
										</button>
									</Tooltip>
								{:else}
									<div class="flex shrink-0 flex-row items-center gap-1.5 self-center">
										<AutomationMenu
											show={openAutomationMenuId === automation.id}
											editHandler={() => {
												goto(`/automations/${automation.id}`);
											}}
											cloneHandler={() => {
												cloneHandler(automation);
											}}
											runHandler={automation.write_access !== false
												? () => {
														runNowHandler(automation);
													}
												: null}
											deleteHandler={canShare(automation)
												? () => {
														deleteTarget = automation;
														showDeleteConfirm = true;
													}
												: null}
											onClose={() => {
												openAutomationMenuId = null;
											}}
										>
											<button
												class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
												type="button"
												data-focus-row={automation.id}
												aria-label={$i18n.t('More')}
												on:click={(e) => {
													e.preventDefault();
													e.stopPropagation();
													openAutomationMenuId =
														openAutomationMenuId === automation.id ? null : automation.id;
												}}
											>
												<EllipsisHorizontal className="size-4" />
											</button>
										</AutomationMenu>

										<div
											class="flex h-6 items-center"
											role="presentation"
											on:click={(e) => {
												e.stopPropagation();
												e.preventDefault();
											}}
										>
											<Tooltip
												content={automation.is_active ? $i18n.t('Enabled') : $i18n.t('Disabled')}
											>
												<Switch
													bind:state={automation.is_active}
													disabled={automation.write_access === false}
													ariaLabel={$i18n.t('Enabled')}
													on:change={() => {
														toggleHandler(automation);
													}}
												/>
											</Tooltip>
										</div>
									</div>
								{/if}
							</div>
						</div>
					{/each}
				</div>

				{#if (total ?? 0) > 30}
					<div class="flex justify-center mt-4 mb-2">
						<Pagination bind:page count={total ?? 0} perPage={30} />
					</div>
				{/if}
			{/if}
		</div>
	{:else}
		<div class="w-full h-full flex justify-center items-center">
			<Spinner className="size-5" />
		</div>
	{/if}
</div>
