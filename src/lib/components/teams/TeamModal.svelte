<script lang="ts">
	import { getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import {
		createNewTeam,
		updateTeamById,
		type Team,
		type TeamPermissions,
		type TeamRole
	} from '$lib/apis/teams';
	import { user } from '$lib/stores';

	import Modal from '$lib/components/common/Modal.svelte';
	import Collapsible from '$lib/components/common/Collapsible.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import EmojiPicker from '$lib/components/common/EmojiPicker.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import XMark from '$lib/components/layout/Sidebar/icons/XMark.svelte';
	import ChevronRight from '$lib/components/layout/Sidebar/icons/ChevronRight.svelte';
	import ModelSettingsLabel from '$lib/components/workspace/Models/ModelSettingsLabel.svelte';
	import TeamIcon from './TeamIcon.svelte';

	const i18n = getContext<any>('i18n');

	export let show = false;
	// The team to edit; null creates one.
	export let team: Team | null = null;
	export let onSaved: (team: Team) => void = () => {};

	let name = '';
	let identifier = '';
	let description = '';
	let icon = '';
	let loading = false;

	// What owners can open to all members (TeamPermissions in models/teams.py); unset means owners only.
	// Literal $i18n.t calls, so i18n:parse keeps the keys.
	let permissionRows: { key: keyof TeamPermissions; label: string; description: string }[];
	$: permissionRows = [
		{
			key: 'manage_team',
			label: $i18n.t('settings.team.manageTeam.label'),
			description: $i18n.t('settings.team.manageTeam.description')
		},
		{
			key: 'manage_pins',
			label: $i18n.t('settings.team.managePins.label'),
			description: $i18n.t('settings.team.managePins.description')
		},
		{
			key: 'manage_members',
			label: $i18n.t('settings.team.manageMembers.label'),
			description: $i18n.t('settings.team.manageMembers.description')
		}
	];
	let permissions: TeamPermissions = {};
	let isPrivate = true;
	// Closed on each open, like FolderModal's Advanced.
	let showAccess = false;
	// The creator becomes an owner, so access and permissions can be set when creating too.
	$: canSetPermissions = !team || team.role === 'owner' || $user?.role === 'admin';

	const init = async () => {
		name = team?.name ?? '';
		identifier = team?.identifier ?? '';
		description = team?.description ?? '';
		icon = team?.meta?.icon ?? '';
		permissions = { ...(team?.permissions ?? {}) };
		isPrivate = team?.is_private ?? true;
		showAccess = false;
		await tick();
		const input = document.getElementById('team-name') as HTMLInputElement | null;
		input?.focus();
		input?.select();
	};

	$: if (show) init();

	const submitHandler = async () => {
		if (!name.trim()) return toast.error($i18n.t('Enter team name'));
		loading = true;
		const form = {
			name,
			identifier: identifier.trim().toUpperCase() || null,
			description: description.trim(),
			meta: { icon: icon || null },
			...(canSetPermissions ? { is_private: isPrivate, permissions } : {})
		};
		const res = await (
			team
				? updateTeamById(localStorage.token, team.id, form)
				: createNewTeam(localStorage.token, form)
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		loading = false;
		if (res) {
			show = false;
			onSaved(res);
		}
	};
</script>

<Modal
	ariaLabel={team ? $i18n.t('Edit Team') : $i18n.t('Create Team')}
	size="md"
	className="bg-base-0 dark:bg-base-900 rounded-3xl"
	bind:show
>
	<div class="flex shrink-0 justify-between px-4 pt-3 pb-1 dark:text-base-300">
		<div class="self-center text-sm">
			{team ? $i18n.t('Edit Team') : $i18n.t('Create Team')}
		</div>
		<button
			aria-label={$i18n.t('Close')}
			class="self-center rounded-lg px-0 py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
			on:click={() => (show = false)}
		>
			<XMark className="size-4" />
		</button>
	</div>

	<div class="flex w-full px-4 dark:text-base-200">
		<form id="team-form" class="flex w-full flex-col" on:submit|preventDefault={submitHandler}>
			<div class="mt-1 flex w-full flex-col">
				<label for="team-name" class="mb-1 block text-xs text-base-500">{$i18n.t('Name')}</label>
				<div class="flex items-center gap-2">
					<EmojiPicker
						side="bottom"
						selected={icon || null}
						onSubmit={(value: string | null) => (icon = value ?? '')}
					>
						<button
							type="button"
							class="flex size-7 shrink-0 items-center justify-center rounded-full text-base-500 hover:bg-base-50/40 dark:text-base-400 dark:hover:bg-base-800/40"
							aria-label={$i18n.t('Change team icon')}
							title={$i18n.t('Change team icon')}
							disabled={loading}
						>
							<TeamIcon team={{ meta: { icon } }} />
						</button>
					</EmojiPicker>
					<input
						id="team-name"
						class="min-w-0 flex-1 bg-transparent text-sm outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
						type="text"
						bind:value={name}
						placeholder={$i18n.t('Enter team name')}
						autocomplete="off"
					/>
				</div>
			</div>

			<!-- A short key like a Jira project key; the server checks the format and that it's unique. -->
			<div class="mt-2">
				<label for="team-identifier" class="mb-1 block text-xs text-base-500"
					>{$i18n.t('Identifier')}</label
				>
				<input
					id="team-identifier"
					class="w-full bg-transparent text-sm uppercase outline-hidden placeholder:text-base-300 placeholder:normal-case dark:placeholder:text-base-700"
					type="text"
					bind:value={identifier}
					placeholder={$i18n.t('A short code for the team, like ENG')}
					maxlength={10}
					autocomplete="off"
					spellcheck="false"
				/>
			</div>

			<div class="my-2">
				<label for="team-description" class="mb-1 block text-xs text-base-500">
					{$i18n.t('Description')}
				</label>
				<Textarea
					id="team-description"
					ariaLabel={$i18n.t('Description')}
					className="w-full bg-transparent text-sm outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
					placeholder={$i18n.t('Enter description')}
					maxSize={200}
					bind:value={description}
				/>
			</div>

			{#if canSetPermissions}
				<!-- Closed by default like FolderModal's Advanced; the heading's note is its dotted tooltip. -->
				<div>
					<hr class="mb-1 w-full border-base-50 dark:border-base-850/30" />
					<Collapsible
						bind:open={showAccess}
						buttonClassName="w-full py-1 text-xs font-normal text-base-600 hover:text-base-900 dark:text-base-400 dark:hover:text-base-100 transition"
					>
						<span class="flex items-center gap-1">
							<ModelSettingsLabel
								label={$i18n.t('settings.team.accessAndPermissions.label')}
								description={$i18n.t('settings.team.accessAndPermissions.description')}
							/>
							<ChevronRight
								className="size-[0.6875rem] transition-transform {showAccess ? 'rotate-90' : ''}"
							/>
						</span>
						<div slot="content" class="mt-2 mb-1 flex flex-col gap-2.5">
							<div class="flex items-center justify-between gap-3">
								<div class="min-w-0">
									<div class="text-xs text-base-800 dark:text-base-200">
										{$i18n.t('settings.team.access.label')}
									</div>
									<div class="text-[0.6875rem] text-base-500 dark:text-base-400">
										{$i18n.t('settings.team.access.description')}
									</div>
								</div>
								<SettingsSelect
									ariaLabel={$i18n.t('settings.team.access.label')}
									className="w-fit shrink-0"
									bind:value={isPrivate}
								>
									<option value={false}>{$i18n.t('Public')}</option>
									<option value={true}>{$i18n.t('Private')}</option>
								</SettingsSelect>
							</div>
							{#each permissionRows as row (row.key)}
								<div class="flex items-center justify-between gap-3">
									<div class="min-w-0">
										<div class="text-xs text-base-800 dark:text-base-200">{row.label}</div>
										<div class="text-[0.6875rem] text-base-500 dark:text-base-400">
											{row.description}
										</div>
									</div>
									<SettingsSelect
										ariaLabel={row.label}
										className="w-fit shrink-0"
										value={permissions[row.key] ?? 'owner'}
										on:change={(e) =>
											(permissions = {
												...permissions,
												[row.key]: (e.target as HTMLSelectElement).value as TeamRole
											})}
									>
										<option value="member">{$i18n.t('Members')}</option>
										<option value="owner">{$i18n.t('Owners')}</option>
									</SettingsSelect>
								</div>
							{/each}
						</div>
					</Collapsible>
				</div>
			{/if}
		</form>
	</div>

	<div class="flex shrink-0 justify-end gap-1.5 px-4 pt-3 pb-4 text-sm font-normal">
		<button
			class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
			type="submit"
			form="team-form"
			disabled={loading}
		>
			{$i18n.t('Save')}
			{#if loading}
				<div class="shrink-0"><Spinner className="size-3" /></div>
			{/if}
		</button>
	</div>
</Modal>
