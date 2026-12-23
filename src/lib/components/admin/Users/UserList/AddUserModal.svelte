<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { createEventDispatcher, getContext, tick } from 'svelte';
	import { addUser } from '$lib/apis/auths';
	import { mobile } from '$lib/stores';

	import { WEBUI_BASE_URL } from '$lib/constants';
	import { formatFileSize, generateInitialsImage, parseCsv } from '$lib/utils';

	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import User from '$lib/components/icons/User.svelte';
	import ShieldCheck from '$lib/components/icons/ShieldCheck.svelte';
	import LockClosed from '$lib/components/icons/LockClosed.svelte';
	import ArrowUpTray from '$lib/components/icons/ArrowUpTray.svelte';
	import ArrowDownTray from '$lib/components/icons/ArrowDownTray.svelte';
	import Document from '$lib/components/icons/Document.svelte';
	import { focusIfLost } from '$lib/utils/listFocus';

	const i18n: any = getContext('i18n');
	const dispatch = createEventDispatcher();

	export let show = false;

	type Role = 'admin' | 'user' | 'pending';

	let view: 'form' | 'import' = 'form';
	let loading = false;
	let createMore = false;
	let showRoleMenu = false;

	let name = '';
	let email = '';
	let password = '';
	let role: Role = 'user';

	let csvFile: File | null = null;
	let csvInput: HTMLInputElement;
	let fileButton: HTMLButtonElement;
	let dragging = false;

	// Literal $i18n.t calls, so i18n:parse keeps the keys.
	$: roles = [
		{ value: 'admin', label: $i18n.t('Admin') },
		{ value: 'user', label: $i18n.t('User') },
		{ value: 'pending', label: $i18n.t('Pending') }
	] as { value: Role; label: string }[];
	$: roleLabel = roles.find((item) => item.value === role)?.label ?? role;

	// The picture the account gets, previewed as the name is typed.
	$: avatar = name.trim() ? generateInitialsImage(name) : '';

	$: if (show) reset();

	const reset = () => {
		view = 'form';
		name = '';
		email = '';
		password = '';
		role = 'user';
		csvFile = null;
		dragging = false;
	};

	// AutomationModal's property rows.
	const rowClass =
		'flex h-7 items-center gap-2 rounded-lg px-2 transition-colors hover:bg-base-50 dark:hover:bg-base-850/50';
	const labelClass =
		'flex w-[5.375rem] shrink-0 items-center gap-1.5 text-xs text-base-500 dark:text-base-400';
	const captionClass = 'text-[0.6875rem] text-base-400 dark:text-base-500';
	const ghostButtonClass =
		'flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0';
	const primaryButtonClass =
		'flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0';

	const createHandler = async () => {
		loading = true;
		const res = await addUser(
			getAccessToken(),
			name,
			email,
			password,
			role,
			avatar || generateInitialsImage(name)
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		loading = false;
		if (!res) return;

		dispatch('save');
		if (createMore) {
			// Keep the role: a batch of new accounts usually shares one.
			name = '';
			email = '';
			password = '';
			await tick();
			if (!$mobile) document.getElementById('add-user-name')?.focus();
		} else {
			show = false;
		}
	};

	const pickFile = (file: File | null | undefined) => {
		if (!file) return;
		if (!file.name.toLowerCase().endsWith('.csv') && file.type !== 'text/csv') {
			toast.error($i18n.t('Click here to select a csv file.'));
			return;
		}
		csvFile = file;
	};

	const importHandler = async () => {
		if (!csvFile) {
			toast.error($i18n.t('File not found.'));
			return;
		}
		loading = true;

		const rows = parseCsv(await csvFile.text(), ',');
		const validRows: { idx: number; columns: string[] }[] = [];

		for (const [idx, row] of rows.entries()) {
			const columns = row.map((col) => col.trim());
			if (idx === 0 || (columns.length === 1 && columns[0] === '')) continue;

			if (columns.length === 4 && ['admin', 'user', 'pending'].includes(columns[3].toLowerCase())) {
				validRows.push({ idx, columns });
			} else {
				toast.error($i18n.t('Row {{row}}: invalid format.', { row: idx + 1 }));
			}
		}

		let userCount = 0;
		const BATCH_SIZE = 10;

		for (let i = 0; i < validRows.length; i += BATCH_SIZE) {
			const batch = validRows.slice(i, i + BATCH_SIZE);
			const results = await Promise.allSettled(
				batch.map(({ idx, columns }) =>
					addUser(
						getAccessToken(),
						columns[0],
						columns[1],
						columns[2],
						columns[3].toLowerCase(),
						generateInitialsImage(columns[0])
					).catch((error) => {
						toast.error($i18n.t('Row {{row}}: {{error}}', { row: idx + 1, error }));
						return null;
					})
				)
			);
			userCount += results.filter((r) => r.status === 'fulfilled' && r.value).length;
		}

		toast.success($i18n.t('Successfully imported {{userCount}} users.', { userCount }));
		loading = false;
		dispatch('save');
		if (userCount > 0) show = false;
	};
</script>

<Modal
	ariaLabel={view === 'import' ? $i18n.t('Import CSV') : $i18n.t('Add User')}
	size="sm"
	bind:show
>
	<form
		class="flex flex-col px-4 pt-3 pb-4"
		on:submit|preventDefault={() => (view === 'import' ? importHandler() : createHandler())}
	>
		<!-- TaskModal's breadcrumb: the import view hangs off the form it came from. -->
		<div class="flex items-center justify-between pb-2">
			<div class="flex min-w-0 items-center gap-1 text-xs text-base-500 dark:text-base-400">
				{#if view === 'import'}
					<button
						type="button"
						class="transition-colors hover:text-base-900 dark:hover:text-base-0"
						on:click={() => (view = 'form')}>{$i18n.t('Add User')}</button
					>
					<span aria-hidden="true">›</span>
					<span>{$i18n.t('Import CSV')}</span>
				{:else}
					<span>{$i18n.t('Add User')}</span>
				{/if}
			</div>
			<button
				type="button"
				aria-label={$i18n.t('Close')}
				class="rounded-lg p-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
				on:click={() => (show = false)}
			>
				<XMark className="size-4" />
			</button>
		</div>

		{#if view === 'form'}
			<div class="flex items-center gap-3 pt-1">
				<div class="size-10 shrink-0">
					{#if avatar}
						<img src={avatar} alt="" class="size-full rounded-full object-cover" />
					{:else}
						<div
							class="flex size-full items-center justify-center rounded-full border border-dashed border-base-200 text-base-300 dark:border-base-0/10 dark:text-base-600"
						>
							<User className="size-4" />
						</div>
					{/if}
				</div>
				<div class="flex min-w-0 flex-1 flex-col">
					<input
						id="add-user-name"
						class="w-full bg-transparent text-base font-medium outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						type="text"
						bind:value={name}
						aria-label={$i18n.t('Name')}
						placeholder={$i18n.t('Name')}
						autocomplete="off"
						required
					/>
					<input
						class="w-full bg-transparent text-sm text-base-600 outline-hidden placeholder:text-base-300 dark:text-base-400 dark:placeholder:text-base-700"
						type="text"
						inputmode="email"
						autocapitalize="off"
						autocorrect="off"
						spellcheck="false"
						bind:value={email}
						aria-label={$i18n.t('Email')}
						placeholder={$i18n.t('Email')}
						autocomplete="off"
						required
					/>
				</div>
			</div>

			<div class="-mx-2 mt-4 flex flex-col">
				<div class={rowClass}>
					<span class={labelClass}
						><ShieldCheck className="size-3 shrink-0" />{$i18n.t('Role')}</span
					>
					<Dropdown bind:show={showRoleMenu} align="start" sideOffset={4}>
						<button
							type="button"
							aria-label={`${$i18n.t('Role')}: ${roleLabel}`}
							class="flex w-fit min-w-0 items-center text-start text-xs leading-6 text-base-700 dark:text-base-300"
						>
							{roleLabel}
						</button>
						<div slot="content">
							<DropdownMenu className="min-w-[9.375rem]">
								{#each roles as item (item.value)}
									<button
										type="button"
										role="menuitemradio"
										aria-checked={role === item.value}
										on:click={() => {
											role = item.value;
											showRoleMenu = false;
										}}
									>
										<span class="flex-1 text-start">{item.label}</span>
										{#if role === item.value}
											<Check className="size-3 text-base-500 dark:text-base-400" />
										{/if}
									</button>
								{/each}
							</DropdownMenu>
						</div>
					</Dropdown>
				</div>

				<div class={rowClass}>
					<label for="add-user-password" class={labelClass}
						><LockClosed className="size-3 shrink-0" />{$i18n.t('Password')}</label
					>
					<SensitiveInput
						id="add-user-password"
						type="password"
						screenReader={false}
						outerClassName="flex min-w-0 flex-1 items-center"
						inputClassName="py-0! text-xs! text-base-700 placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
						showButtonClassName="text-base-400 hover:text-base-700 dark:text-base-500 dark:hover:text-base-300"
						bind:value={password}
						placeholder={$i18n.t('Enter Your Password')}
						autocomplete="new-password"
						required
					/>
				</div>
			</div>

			<div class="mt-5 flex items-center gap-2">
				<button type="button" class="-ms-2.5 {ghostButtonClass}" on:click={() => (view = 'import')}>
					<ArrowUpTray className="size-3" strokeWidth="2" />
					{$i18n.t('Import CSV')}
				</button>
				<label
					class="ms-auto me-1 flex items-center gap-2 text-xs text-base-500 dark:text-base-400"
				>
					<Switch bind:state={createMore} ariaLabel={$i18n.t('Create more')} />
					{$i18n.t('Create more')}
				</label>
				<button type="button" class={ghostButtonClass} on:click={() => (show = false)}>
					{$i18n.t('Cancel')}
				</button>
				<button type="submit" class={primaryButtonClass} disabled={loading}>
					{$i18n.t('Create')}
					{#if loading}<Spinner className="size-3" />{/if}
				</button>
			</div>
		{:else}
			<input
				bind:this={csvInput}
				type="file"
				accept=".csv,text/csv"
				hidden
				on:change={(e) => {
					pickFile(e.currentTarget.files?.[0]);
					e.currentTarget.value = '';
				}}
			/>

			{#if csvFile}
				<div
					class="mt-1 flex h-14 items-center gap-3 rounded-xl border border-base-100 px-3 dark:border-base-0/[0.06]"
				>
					<div
						class="flex size-8 shrink-0 items-center justify-center rounded-lg bg-base-50 text-base-500 dark:bg-base-850 dark:text-base-400"
					>
						<Document className="size-4" strokeWidth="1.5" />
					</div>
					<div class="min-w-0 flex-1">
						<div class="truncate text-xs text-base-800 dark:text-base-200">{csvFile.name}</div>
						<div class={captionClass}>{formatFileSize(csvFile.size)}</div>
					</div>
					<button
						type="button"
						aria-label={$i18n.t('Remove')}
						class="rounded-lg p-1 text-base-400 transition hover:text-base-700 disabled:opacity-60 dark:text-base-500 dark:hover:text-base-200"
						disabled={loading}
						on:click={() => {
							csvFile = null;
							tick().then(() => focusIfLost(fileButton));
						}}
					>
						<XMark className="size-3.5" />
					</button>
				</div>
			{:else}
				<button
					bind:this={fileButton}
					type="button"
					class="mt-1 flex h-28 w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed text-xs transition-colors {dragging
						? 'border-base-400 bg-base-50 text-base-900 dark:border-base-500 dark:bg-base-850/50 dark:text-base-0'
						: 'border-base-200 text-base-500 hover:bg-base-50 hover:text-base-900 dark:border-base-0/10 dark:text-base-400 dark:hover:bg-base-850/50 dark:hover:text-base-0'}"
					on:click={() => csvInput?.click()}
					on:dragover|preventDefault={() => (dragging = true)}
					on:dragleave={() => (dragging = false)}
					on:drop|preventDefault={(e) => {
						dragging = false;
						pickFile(e.dataTransfer?.files?.[0]);
					}}
				>
					<ArrowUpTray className="size-4" strokeWidth="1.5" />
					{dragging ? $i18n.t('Drop to upload') : $i18n.t('Click here to select a csv file.')}
				</button>
			{/if}

			<div class="mt-3 {captionClass}">{$i18n.t('Columns')}</div>
			<div class="mt-1 flex flex-wrap items-center gap-1">
				{#each [$i18n.t('Name'), $i18n.t('Email'), $i18n.t('Password'), $i18n.t('Role')] as column, idx}
					<span
						class="rounded-md bg-base-50 px-1.5 py-0.5 text-[0.6875rem] text-base-600 dark:bg-base-850 dark:text-base-300"
						><span class="text-base-400 dark:text-base-500">{idx + 1}</span> {column}</span
					>
				{/each}
			</div>
			<a
				class="mt-2 flex w-fit items-center gap-1.5 text-[0.6875rem] text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-0"
				href="{WEBUI_BASE_URL}/static/user-import.csv"
				download
			>
				<ArrowDownTray className="size-3" strokeWidth="2" />
				{$i18n.t('Click here to download user import template file.')}
			</a>

			<div class="mt-5 flex items-center justify-end gap-2">
				<button type="button" class={ghostButtonClass} on:click={() => (view = 'form')}>
					{$i18n.t('Back')}
				</button>
				<button type="submit" class={primaryButtonClass} disabled={loading || !csvFile}>
					{$i18n.t('Import')}
					{#if loading}<Spinner className="size-3" />{/if}
				</button>
			</div>
		{/if}
	</form>
</Modal>
