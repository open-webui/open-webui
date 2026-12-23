<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getAccessToken } from '$lib/stores/session';
	import { withListFocus } from '$lib/utils/listFocus';
	import { resolveLocalizedResource } from '$lib/utils/localizedContent';
	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import { toast } from 'svelte-sonner';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	dayjs.extend(relativeTime);

	import { WEBUI_NAME, config, functions as _functions, models, settings, user } from '$lib/stores';
	import { onMount, getContext, tick, onDestroy } from 'svelte';

	import {
		createNewFunction,
		deleteFunctionById,
		exportFunctions,
		getFunctionById,
		getFunctionList,
		getFunctions,
		loadFunctionByUrl,
		toggleFunctionById,
		toggleGlobalById,
		updateFunctionById
	} from '$lib/apis/functions';

	import Tooltip from '../common/Tooltip.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import ConfirmDialog from '../common/ConfirmDialog.svelte';
	import { getModels } from '$lib/apis';
	import FunctionMenu from './Functions/FunctionMenu.svelte';
	import EllipsisHorizontal from '../icons/EllipsisHorizontal.svelte';
	import Switch from '../common/Switch.svelte';
	import ValvesModal from '../workspace/common/ValvesModal.svelte';
	import ManifestModal from '../workspace/common/ManifestModal.svelte';
	import Heart from '../icons/Heart.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import GarbageBin from '../icons/GarbageBin.svelte';
	import Search from '../icons/Search.svelte';
	import XMark from '../icons/XMark.svelte';
	import ImportModal from '../ImportModal.svelte';
	import CommunityDiscover from '../workspace/common/CommunityDiscover.svelte';
	import FunctionEditor from './Functions/FunctionEditor.svelte';
	import { capitalizeFirstLetter, compareVersion, extractFrontmatter } from '$lib/utils';
	import { announce } from '$lib/utils/announce';
	import { COMMUNITY_ORIGINS, WEBUI_VERSION } from '$lib/constants';
	import Spinner from '../common/Spinner.svelte';
	import SplitCreateButton from '../common/SplitCreateButton.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import ChevronUp from '../icons/ChevronUp.svelte';

	// The function an address asks for: an id, or 'create' for a new one.
	export let openFunctionId = '';

	let listElement: HTMLElement;
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	let shiftKey = false;

	let functionsImportInputElement: HTMLInputElement;
	let importFiles;

	let viewOption = '';
	let sortKey = 'updated_at';
	let sortDirection = 'desc';
	let openFunctionMenuId: string | null = null;

	let query = '';
	let searchInput: HTMLInputElement;
	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let selectedTag = '';
	let selectedType = '';

	let showImportModal = false;

	let showConfirm = false;

	let showManifestModal = false;
	let showValvesModal = false;
	let selectedFunction = null;

	let showDeleteConfirm = false;

	let loaded = false;
	let functions = null;
	let filteredItems = [];

	const handleSearchInput = () => {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			setFilteredItems();
		}, 300);
	};

	const downloadFunctions = async () => {
		const _functions = await exportFunctions(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (_functions) {
			let blob = new Blob([JSON.stringify(_functions)], {
				type: 'application/json'
			});
			saveAs(blob, `functions-export-${Date.now()}.json`);
		}
	};

	$: if (
		functions &&
		selectedType !== undefined &&
		viewOption !== undefined &&
		sortKey !== undefined &&
		sortDirection !== undefined
	) {
		setFilteredItems();
	}

	const setFilteredItems = () => {
		filteredItems = (functions ?? [])
			.filter(
				(f) =>
					(selectedType !== '' ? f.type === selectedType : true) &&
					(query === '' ||
						f.name.toLowerCase().includes(query.toLowerCase()) ||
						resolveLocalizedResource(f, $i18n.language)
							.toLowerCase()
							.includes(query.toLowerCase()) ||
						f.id.toLowerCase().includes(query.toLowerCase()) ||
						(f.user?.name || '').toLowerCase().includes(query.toLowerCase()) ||
						(f.user?.email || '').toLowerCase().includes(query.toLowerCase()) ||
						(f.user?.username || '').toLowerCase().includes(query.toLowerCase())) &&
					(viewOption === '' ||
						(viewOption === 'created' && f.user_id === $user?.id) ||
						(viewOption === 'shared' && f.user_id !== $user?.id))
			)
			.sort((a, b) => {
				const direction = sortDirection === 'asc' ? 1 : -1;

				if (sortKey === 'name') {
					return direction * (a.name ?? '').localeCompare(b.name ?? '');
				}

				return direction * ((a.updated_at ?? 0) - (b.updated_at ?? 0));
			});
	};

	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: string) => {
		if (sortKey === key) {
			sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
		} else {
			sortKey = key;
			sortDirection = key === 'updated_at' ? 'desc' : 'asc';
		}
		announce(sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	// The editor opens in place of the list, for a new function, a copy or an existing one.
	let editor: { func: any; edit: boolean; clone: boolean } | null = null;

	const openFunction = async (func: { id: string }) => {
		const item = await getFunctionById(getAccessToken(), func.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (item) editor = { func: item, edit: true, clone: false };
	};

	const refreshFunctions = async () => {
		functions = await getFunctionList(getAccessToken()).catch(() => functions);
		_functions.set(await getFunctions(getAccessToken()));
		models.set(await getModels(getAccessToken(), false, true));
	};

	const saveHandler = async (data: any) => {
		const manifest: Record<string, string> = extractFrontmatter(data.content);
		if (compareVersion(manifest?.required_open_webui_version ?? '0.0.0', WEBUI_VERSION)) {
			// LICENSE covers this Open WebUI wordmark.
			// Do not alter, remove, obscure, or replace it except as LICENSE permits:
			// https://docs.openwebui.com/license.
			toast.error(
				$i18n.t(
					'Open WebUI version (v{{OPEN_WEBUI_VERSION}}) is lower than required version (v{{REQUIRED_VERSION}})',
					{
						OPEN_WEBUI_VERSION: WEBUI_VERSION,
						REQUIRED_VERSION: manifest?.required_open_webui_version ?? '0.0.0'
					}
				)
			);
			return;
		}

		const editingId = editor?.edit ? editor.func.id : null;
		const body = {
			id: data.id,
			name: data.name,
			meta: data.meta,
			content: data.content,
			commit_message: data.commit_message
		};
		const res = await (
			editingId
				? updateFunctionById(getAccessToken(), editingId, body)
				: createNewFunction(getAccessToken(), body)
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success(
				editingId
					? $i18n.t('Function updated successfully')
					: $i18n.t('Function created successfully')
			);
			await refreshFunctions();
			// A new function goes back to the list; an edit stays open.
			if (!editingId) editor = null;
		}
		return res;
	};

	// openwebui.com opens the create address in a new window and posts the function it shares.
	const receiveCommunityFunction = (event: MessageEvent) => {
		// 'loaded' is the site answering a share, not a function.
		if (!COMMUNITY_ORIGINS.includes(event.origin) || event.data === 'loaded') return;
		editor = { func: JSON.parse(event.data), edit: false, clone: false };
	};

	const shouldIgnoreRowClick = (target: EventTarget | null) => {
		return target instanceof Element && !!target.closest('button, a, input, [role="menu"]');
	};
	const shareHandler = async (func) => {
		const item = await getFunctionById(getAccessToken(), func.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		// LICENSE covers this Open WebUI Community wordmark.
		// Do not alter, remove, obscure, or replace it except as LICENSE permits:
		// https://docs.openwebui.com/license.
		toast.success($i18n.t('Redirecting you to Open WebUI Community'));

		const url = 'https://openwebui.com';

		const tab = await window.open(`${url}/functions/create`, '_blank');

		// Define the event handler function
		const messageHandler = (event) => {
			if (event.origin !== url) return;
			if (event.data === 'loaded') {
				tab.postMessage(JSON.stringify(item), '*');

				// Remove the event listener after handling the message
				window.removeEventListener('message', messageHandler);
			}
		};

		window.addEventListener('message', messageHandler, false);
		console.log(item);
	};

	const cloneHandler = async (func) => {
		const _function = await getFunctionById(getAccessToken(), func.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (_function) {
			editor = {
				func: {
					..._function,
					id: `${_function.id}_clone`,
					name: `${_function.name} (${$i18n.t('Clone')})`
				},
				edit: false,
				clone: true
			};
		}
	};

	const exportHandler = async (func) => {
		const _function = await getFunctionById(getAccessToken(), func.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (_function) {
			let blob = new Blob([JSON.stringify([_function])], {
				type: 'application/json'
			});
			saveAs(blob, `function-${_function.id}-export-${Date.now()}.json`);
		}
	};

	const deleteHandler = async (func) => {
		const res = await deleteFunctionById(getAccessToken(), func.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Function deleted successfully'));
			functions = functions.filter((f) => f.id !== func.id);

			_functions.set(await getFunctions(getAccessToken()));
			models.set(await getModels(getAccessToken(), false, true));
		}
	};

	const toggleGlobalHandler = async (func) => {
		const res = await toggleGlobalById(getAccessToken(), func.id).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			if (func.is_global) {
				func.type === 'filter'
					? toast.success($i18n.t('Filter is now globally enabled'))
					: toast.success($i18n.t('Function is now globally enabled'));
			} else {
				func.type === 'filter'
					? toast.success($i18n.t('Filter is now globally disabled'))
					: toast.success($i18n.t('Function is now globally disabled'));
			}

			_functions.set(await getFunctions(getAccessToken()));
			models.set(await getModels(getAccessToken(), false, true));
		}
	};

	$: createActions = [
		{
			id: 'functions-new',
			label: $i18n.t('Create'),
			onClick: () => {
				editor = { func: null, edit: false, clone: false };
			}
		},
		{
			id: 'functions-import-link',
			label: $i18n.t('Import from URL'),
			onClick: () => {
				showImportModal = true;
			}
		},
		{
			id: 'functions-import',
			label: $i18n.t('Import JSON'),
			onClick: () => functionsImportInputElement?.click(),
			visible: $user?.role === 'admin'
		},
		{
			id: 'functions-export',
			label: $i18n.t('Export JSON'),
			onClick: downloadFunctions,
			visible: $user?.role === 'admin' && (functions ?? []).length > 0
		}
	];

	onMount(async () => {
		viewOption = localStorage?.workspaceViewOption || '';
		functions = await getFunctionList(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return [];
		});

		await tick();
		loaded = true;

		if (openFunctionId === 'create') {
			editor = { func: null, edit: false, clone: false };
			window.addEventListener('message', receiveCommunityFunction);
			window.opener?.postMessage('loaded', '*');
		} else if (openFunctionId) {
			openFunction({ id: openFunctionId });
		}

		const onKeyDown = (event) => {
			if (event.key === 'Shift') {
				shiftKey = true;
			}
		};

		const onKeyUp = (event) => {
			if (event.key === 'Shift') {
				shiftKey = false;
			}
		};

		const onBlur = () => {
			shiftKey = false;
		};

		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);
		window.addEventListener('blur', onBlur);

		return () => {
			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);
			window.removeEventListener('blur', onBlur);
		};
	});

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
		window.removeEventListener('message', receiveCommunityFunction);
	});
</script>

<svelte:head>
	<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	<title>
		{$i18n.t('Functions')} / {$WEBUI_NAME}
	</title>
</svelte:head>

<ImportModal
	bind:show={showImportModal}
	loadUrlHandler={async (url) => {
		return await loadFunctionByUrl(getAccessToken(), url);
	}}
	onImport={(func) => {
		editor = { func, edit: false, clone: true };
	}}
/>

{#if loaded && editor}
	{#key editor}
		<FunctionEditor
			edit={editor.edit}
			clone={editor.clone}
			id={editor.func?.id ?? ''}
			name={editor.func?.name ?? ''}
			meta={editor.func?.meta ?? { description: '' }}
			content={editor.func?.content ?? ''}
			version_id={editor.func?.version_id ?? null}
			onProduction={refreshFunctions}
			onSave={saveHandler}
			onBack={() => {
				editor = null;
			}}
		/>
	{/key}
{:else if loaded}
	<div class="w-full">
		<input
			id="documents-import-input"
			bind:this={functionsImportInputElement}
			bind:files={importFiles}
			type="file"
			accept=".json"
			hidden
			on:change={() => {
				console.log(importFiles);
				showConfirm = true;
			}}
		/>

		<div bind:this={listElement} class="space-y-1">
			<div class="flex h-8 flex-1 items-center w-full gap-2">
				<div class="flex min-w-0 flex-1">
					<div class=" self-center ms-1 me-3">
						<Search className="size-3.5" />
					</div>
					<div class="sr-only" aria-live="polite" aria-atomic="true">
						{#if query !== '' || selectedType !== ''}
							{filteredItems.length === 0
								? $i18n.t('No functions found')
								: filteredItems.length === 1
									? $i18n.t('1 item')
									: $i18n.t('{{count}} items', { count: filteredItems.length })}
						{/if}
					</div>
					<input
						bind:this={searchInput}
						class=" w-full text-sm pe-4 py-1 rounded-e-xl outline-hidden bg-transparent"
						data-focus-fallback
						bind:value={query}
						on:input={handleSearchInput}
						placeholder={$i18n.t('Search Functions')}
						aria-label={$i18n.t('Search Functions')}
					/>

					{#if query}
						<div class="self-center ps-1.5 translate-y-[0.5px] rounded-s-xl bg-transparent">
							<button
								class="py-0.5 rounded-full transition hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
								aria-label={$i18n.t('Clear search')}
								on:click={() => {
									query = '';
									handleSearchInput();
									searchInput?.focus();
								}}
							>
								<XMark className="size-3" strokeWidth="2" />
							</button>
						</div>
					{/if}
				</div>

				<div class="flex shrink-0 items-center gap-1">
					<FilterMenu
						sections={[
							{
								label: $i18n.t('Owner'),
								value: viewOption,
								items: [
									{ value: 'created', label: $i18n.t('Created by you') },
									{ value: 'shared', label: $i18n.t('Shared with you') }
								],
								onChange: (value) => {
									viewOption = value;
									localStorage.workspaceViewOption = value;
								}
							},
							{
								label: $i18n.t('Type'),
								value: selectedType,
								items: [
									{ value: 'pipe', label: $i18n.t('Pipe') },
									{ value: 'filter', label: $i18n.t('Filter') },
									{ value: 'action', label: $i18n.t('Action') },
									{ value: 'event', label: $i18n.t('Event') }
								],
								onChange: (value) => (selectedType = value)
							}
						]}
					/>
					<SplitCreateButton actions={createActions} />
				</div>
			</div>

			{#if (filteredItems ?? []).length !== 0}
				<div class="@container my-1">
					<div
						class="flex w-full items-center gap-2 px-1.5 pb-0.5 text-xs text-base-400 dark:text-base-600"
					>
						<span id={sortOrderId} hidden
							>{sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
						>
						<button
							class="flex min-w-0 flex-1 items-center gap-1 py-0.5 text-start"
							type="button"
							on:click={() => setSortKey('name')}
							aria-describedby={sortKey === 'name' ? sortOrderId : undefined}
						>
							{$i18n.t('Title')}
							{#if sortKey === 'name'}
								{#if sortDirection === 'asc'}
									<ChevronUp className="size-2" />
								{:else}
									<ChevronDown className="size-2" />
								{/if}
							{/if}
						</button>

						<div class="hidden w-44 shrink-0 md:block"></div>

						<button
							class="@max-[36rem]:hidden flex w-36 shrink-0 items-center justify-end gap-1 py-0.5 text-end"
							type="button"
							on:click={() => setSortKey('updated_at')}
							aria-describedby={sortKey === 'updated_at' ? sortOrderId : undefined}
						>
							{$i18n.t('Updated at')}
							{#if sortKey === 'updated_at'}
								{#if sortDirection === 'asc'}
									<ChevronUp className="size-2" />
								{:else}
									<ChevronDown className="size-2" />
								{/if}
							{/if}
						</button>
					</div>

					<div class="grid gap-y-0.5">
						{#each filteredItems as func (func.id)}
							<div
								class="group flex min-h-8 w-full cursor-pointer items-center gap-2 overflow-hidden rounded-xl px-2 py-1 text-start"
								role="presentation"
								on:click={(e) => {
									if (shouldIgnoreRowClick(e.target)) return;
									openFunction(func);
								}}
							>
								<div class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
									<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
										<div class="flex min-w-0 items-center gap-2 overflow-hidden">
											<div class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
												<div
													class="shrink-0 rounded-sm bg-base-500/20 px-1 text-[0.625rem] uppercase leading-4 text-base-700 dark:text-base-200"
												>
													{func.type}
												</div>

												<Tooltip content={func.id} className="min-w-0" placement="top-start">
													<button
														type="button"
														class="focus-ring block max-w-full truncate rounded text-start text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
														on:click={() => openFunction(func)}
														>{resolveLocalizedResource(func, $i18n.language)}</button
													>
												</Tooltip>

												{#if func?.meta?.manifest?.version}
													<div
														class="min-w-0 max-w-[40%] shrink-0 truncate text-[0.6875rem] leading-5 text-base-500"
													>
														v{func?.meta?.manifest?.version ?? ''}
													</div>
												{/if}

												<Tooltip
													className="@max-[36rem]:hidden flex shrink-0"
													content={dayjs(func.updated_at * 1000)
														.locale($i18n.language)
														.format('LLLL')}
												>
													<div
														class="shrink-0 truncate text-[0.6875rem] leading-5 text-base-400 dark:text-base-600"
													>
														{dayjs(func.updated_at * 1000)
															.locale($i18n.language)
															.fromNow()}
													</div>
												</Tooltip>
											</div>
										</div>

										{#if resolveLocalizedResource(func, $i18n.language, 'description')}
											<Tooltip
												content={resolveLocalizedResource(func, $i18n.language, 'description')}
												className="min-w-0"
												placement="top-start"
											>
												<div
													class="mt-0.5 truncate text-[0.6875rem] leading-4 text-base-400 dark:text-base-600"
												>
													{resolveLocalizedResource(func, $i18n.language, 'description')}
												</div>
											</Tooltip>
										{/if}
									</div>
								</div>

								<div
									class="hidden max-w-44 shrink-0 self-center truncate text-end text-[0.6875rem] leading-5 text-base-500 dark:text-base-500 md:block"
								>
									<ProfilePreview user={func?.user ?? null} side="left">
										<span class="flex max-w-44 items-center gap-1.75">
											<ProfileImage
												src={func?.user?.id
													? `/api/v1/users/${func.user.id}/profile/image`
													: '/user.png'}
												className="size-4 shrink-0 rounded-full!"
											/>
											<span class="min-w-0 max-w-24 truncate">
												{capitalizeFirstLetter(
													func?.user?.name ?? func?.user?.email ?? $i18n.t('Deleted User')
												)}
											</span>
										</span>
									</ProfilePreview>
								</div>

								<div class="ms-2 flex shrink-0 flex-row items-center gap-1.5 self-center">
									{#if shiftKey}
										<Tooltip content={$i18n.t('Delete')}>
											<button
												class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
												type="button"
												aria-label={$i18n.t('Delete')}
												on:click={(e) => {
													e.preventDefault();
													e.stopPropagation();
													deleteHandler(func);
												}}
											>
												<GarbageBin className="size-4" />
											</button>
										</Tooltip>
									{:else}
										{#if func?.meta?.manifest?.funding_url ?? false}
											<Tooltip content={$i18n.t('Support')}>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													aria-label={$i18n.t('Support')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														selectedFunction = func;
														showManifestModal = true;
													}}
												>
													<Heart className="size-4" />
												</button>
											</Tooltip>
										{/if}

										<Tooltip content={$i18n.t('Valves')}>
											<button
												class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
												type="button"
												aria-label={$i18n.t('Valves')}
												on:click={(e) => {
													e.preventDefault();
													e.stopPropagation();
													selectedFunction = func;
													showValvesModal = true;
												}}
											>
												<svg
													xmlns="http://www.w3.org/2000/svg"
													fill="none"
													viewBox="0 0 24 24"
													stroke-width="1.5"
													stroke="currentColor"
													class="size-4"
												>
													<path
														stroke-linecap="round"
														stroke-linejoin="round"
														d="M9.594 3.94c.09-.542.56-.940 1.11-.940h2.593c.55 0 1.02.398 1.11.940l.213 1.281c.063.374.313.686.645.870.074.040.147.083.220.127.325.196.720.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.370.490l1.296 2.247a1.125 1.125 0 0 1-.260 1.431l-1.003.827c-.293.241-.438.613-.430.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.750.430.991l1.004.827c.424.350.534.955.260 1.430l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.750-.072-1.076.124a6.47 6.47 0 0 1-.220.128c-.331.183-.581.495-.644.869l-.213 1.281c-.090.543-.560.940-1.110.940h-2.594c-.550 0-1.019-.398-1.110-.940l-.213-1.281c-.062-.374-.312-.686-.644-.870a6.52 6.52 0 0 1-.220-.127c-.325-.196-.720-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.490l-1.297-2.247a1.125 1.125 0 0 1 .260-1.431l1.004-.827c.292-.240.437-.613.430-.991a6.932 6.932 0 0 1 0-.255c.007-.380-.138-.751-.430-.992l-1.004-.827a1.125 1.125 0 0 1-.260-1.430l1.297-2.247a1.125 1.125 0 0 1 1.370-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.220-.128.332-.183.582-.495.644-.869l.214-1.280Z"
													/>
													<path
														stroke-linecap="round"
														stroke-linejoin="round"
														d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
													/>
												</svg>
											</button>
										</Tooltip>

										<FunctionMenu
											{func}
											show={openFunctionMenuId === func.id}
											editHandler={() => {
												openFunction(func);
											}}
											shareHandler={() => {
												shareHandler(func);
											}}
											cloneHandler={() => {
												cloneHandler(func);
											}}
											exportHandler={() => {
												exportHandler(func);
											}}
											deleteHandler={async () => {
												selectedFunction = func;
												showDeleteConfirm = true;
											}}
											toggleGlobalHandler={() => {
												if (['filter', 'action'].includes(func.type)) {
													toggleGlobalHandler(func);
												}
											}}
											onClose={() => {
												openFunctionMenuId = null;
											}}
										>
											<button
												class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
												type="button"
												data-focus-row={func.id}
												aria-label={$i18n.t('More')}
												on:click={(e) => {
													e.preventDefault();
													e.stopPropagation();
													openFunctionMenuId = openFunctionMenuId === func.id ? null : func.id;
												}}
											>
												<EllipsisHorizontal className="size-4" />
											</button>
										</FunctionMenu>

										<div
											class="flex h-6 items-center"
											role="presentation"
											on:click={(e) => {
												e.stopPropagation();
												e.preventDefault();
											}}
										>
											<Tooltip content={func.is_active ? $i18n.t('Enabled') : $i18n.t('Disabled')}>
												<Switch
													bind:state={func.is_active}
													ariaLabel={$i18n.t('Enabled')}
													on:change={async () => {
														toggleFunctionById(getAccessToken(), func.id);
														models.set(await getModels(getAccessToken(), false, true));
													}}
												/>
											</Tooltip>
										</div>
									{/if}
								</div>
							</div>
						{/each}
					</div>
				</div>
			{:else}
				<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
					<div class="max-w-sm text-center text-base-900 dark:text-base-100">
						<div class="mb-1.5 text-sm">{$i18n.t('No functions found')}</div>
						<div class="text-center text-xs leading-5 text-base-500">
							{$i18n.t('Try adjusting your search or filter to find what you are looking for.')}
						</div>
					</div>
				</div>
			{/if}
		</div>

		<!-- <div class=" text-base-500 text-xs mt-1 mb-2">
	ⓘ {$i18n.t(
		'Admins have access to all tools at all times; users need tools assigned per model in the workspace.'
	)}
</div> -->

		{#if $config?.features.enable_community_sharing}
			<CommunityDiscover
				href="https://openwebui.com/search?type=function"
				title={$i18n.t('Discover a function')}
				description={$i18n.t('Discover, download, and explore custom functions')}
			/>
		{/if}
	</div>

	<DeleteConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete function?')}
		on:confirm={() => withListFocus(listElement, selectedFunction, deleteHandler)}
	>
		<div class=" text-sm text-base-500 truncate">
			{$i18n.t('This will delete')}
			<span class="  font-normal">{resolveLocalizedResource(selectedFunction, $i18n.language)}</span
			>.
		</div>
	</DeleteConfirmDialog>

	<ManifestModal bind:show={showManifestModal} manifest={selectedFunction?.meta?.manifest ?? {}} />
	<ValvesModal
		bind:show={showValvesModal}
		type="function"
		id={selectedFunction?.id ?? null}
		meta={selectedFunction?.meta}
		on:save={async () => {
			await tick();
			models.set(await getModels(getAccessToken(), false, true));
		}}
	/>

	<ConfirmDialog
		bind:show={showConfirm}
		on:confirm={() => {
			const reader = new FileReader();
			reader.onload = async (event) => {
				const _functions = JSON.parse(event.target.result);
				console.log(_functions);

				let imported = false;
				for (let func of _functions) {
					if ('function' in func) {
						// Required for Community JSON import
						func = func.function;
					}

					const res = await createNewFunction(getAccessToken(), func).catch((error) => {
						toast.error(`${error}`);
						return null;
					});
					if (res) imported = true;
				}

				if (imported) toast.success($i18n.t('Functions imported successfully'));
				functions = await getFunctionList(getAccessToken());
				_functions.set(await getFunctions(getAccessToken()));
				models.set(await getModels(getAccessToken(), false, true));
				importFiles = null;
				functionsImportInputElement.value = '';
			};

			reader.readAsText(importFiles[0]);
		}}
	>
		<div class="text-sm text-base-500">
			<div class=" bg-yellow-500/20 text-yellow-700 dark:text-yellow-200 rounded-lg px-4 py-3">
				<div>{$i18n.t('Please carefully review the following warnings:')}</div>

				<ul class=" mt-1 list-disc ps-4 text-xs">
					<li>{$i18n.t('Functions allow arbitrary code execution.')}</li>
					<li>{$i18n.t('Do not install functions from sources you do not fully trust.')}</li>
				</ul>
			</div>

			<div class="my-3">
				{$i18n.t(
					'I acknowledge that I have read and I understand the implications of my action. I am aware of the risks associated with executing arbitrary code and I have verified the trustworthiness of the source.'
				)}
			</div>
		</div>
	</ConfirmDialog>
{:else}
	<div class="w-full h-full flex justify-center items-center">
		<Spinner className="size-5" />
	</div>
{/if}
