<script context="module" lang="ts">
	import type ScheduleTrigger from '$lib/components/automations/ScheduleTrigger.svelte';

	export type TriggerCard = {
		fields?: ScheduleTrigger;
		frequency?: string;
		showMenu?: boolean;
		trigger?: HTMLButtonElement;
	};
</script>

<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { copyToClipboard } from '$lib/utils';
	import { focusIfLost } from '$lib/utils/listFocus';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ScheduleTriggerFields from '$lib/components/automations/ScheduleTrigger.svelte';
	import ClockRotateRight from '$lib/components/icons/ClockRotateRight.svelte';
	import Calendar from '$lib/components/icons/Calendar.svelte';
	import CodeBracket from '$lib/components/icons/CodeBracket.svelte';
	import LinkIcon from '$lib/components/icons/Link.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';

	const i18n: typeof i18nType = getContext('i18n');

	/** One card per schedule; the webhook's card follows when it is on. */
	export let scheduleRows: TriggerCard[] = [];
	export let webhookEnabled = false;
	export let webhookAllowGet = false;
	export let allowWebhook = false;
	/** Empty until the automation is saved. */
	export let hookUrl = '';
	export let onRegenerate: () => void = () => {};
	export let canEdit = true;
	export let canManage = true;
	/** The start shown for a stored rule saved without one. */
	export let fallbackStart = '';
	export let onChange: () => void = () => {};

	const rowClass =
		'flex h-7 items-center gap-2 rounded-lg px-2 transition-colors hover:bg-base-50 dark:hover:bg-base-850/50';

	const webhookCard: TriggerCard = {};
	let addTriggerButton: HTMLButtonElement;
	$: triggerCards = [...scheduleRows, ...(webhookEnabled ? [webhookCard] : [])];
	$: triggerKinds = [
		{ key: 'SCHEDULE', label: $i18n.t('Schedule'), icon: ClockRotateRight },
		{ key: 'ONCE', label: $i18n.t('Once'), icon: Calendar },
		{ key: 'CUSTOM', label: $i18n.t('Custom'), icon: CodeBracket },
		{ key: 'WEBHOOK', label: $i18n.t('Webhook'), icon: LinkIcon }
	];
	const kindOf = (card: TriggerCard) =>
		card === webhookCard
			? 'WEBHOOK'
			: card.frequency === 'ONCE' || card.frequency === 'CUSTOM'
				? card.frequency
				: 'SCHEDULE';

	const setTriggerKind = async (card: TriggerCard, kind: string) => {
		card.showMenu = false;
		if (kind === kindOf(card)) return;
		let next = card;
		if (kind === 'WEBHOOK') {
			scheduleRows = scheduleRows.filter((other) => other !== card);
			webhookEnabled = true;
			next = webhookCard;
		} else if (card === webhookCard) {
			webhookEnabled = false;
			next = { frequency: kind === 'SCHEDULE' ? 'DAILY' : kind };
			scheduleRows = [...scheduleRows, next];
		} else {
			card.frequency = kind === 'SCHEDULE' ? 'DAILY' : kind;
			scheduleRows = scheduleRows;
		}
		await tick();
		onChange();
		focusIfLost(next.trigger);
	};

	const removeTrigger = async (card: TriggerCard) => {
		const index = triggerCards.indexOf(card);
		if (card === webhookCard) webhookEnabled = false;
		else scheduleRows = scheduleRows.filter((other) => other !== card);
		onChange();
		await tick();
		focusIfLost((triggerCards[index] ?? triggerCards[index - 1])?.trigger ?? addTriggerButton);
	};
</script>

{#each triggerCards as card (card)}
	{@const kind = triggerKinds.find((option) => option.key === kindOf(card))}
	<div
		class="group flex items-start gap-2 rounded-lg px-2 transition-colors hover:bg-base-50 dark:hover:bg-base-850/50"
		inert={!(card === webhookCard ? canEdit : canManage) || undefined}
	>
		<div class="flex h-7 w-[5.375rem] shrink-0 items-center">
			<Dropdown bind:show={card.showMenu} align="start" sideOffset={4}>
				<button
					bind:this={card.trigger}
					type="button"
					aria-label={`${$i18n.t('Trigger')}: ${kind?.label}`}
					class="flex min-w-0 items-center gap-1.5 text-xs text-base-500 transition-colors hover:text-base-800 dark:text-base-400 dark:hover:text-base-200"
				>
					<svelte:component this={kind?.icon} className="size-3 shrink-0" />
					<span class="truncate">{kind?.label}</span>
				</button>
				<div slot="content">
					<DropdownMenu className="min-w-[9.375rem]">
						{#each triggerKinds.filter((option) => option.key !== 'WEBHOOK' || card === webhookCard || (canEdit && allowWebhook && !webhookEnabled)) as option (option.key)}
							<button
								role="menuitemradio"
								aria-checked={option.key === kind?.key}
								type="button"
								class="flex h-7 w-full select-none items-center gap-2 rounded-lg px-2 text-xs transition hover:bg-base-50/40 dark:hover:bg-base-0/4"
								on:click={() => setTriggerKind(card, option.key)}
							>
								<svelte:component this={option.icon} className="size-3 shrink-0" />
								<span class="flex-1 text-start">{option.label}</span>
								{#if option.key === kind?.key}
									<Check className="size-3 text-base-500 dark:text-base-400" />
								{/if}
							</button>
						{/each}
					</DropdownMenu>
				</div>
			</Dropdown>
		</div>

		<div class="min-w-0 flex-1">
			{#if card === webhookCard}
				<div class="flex min-h-7 min-w-0 items-center gap-2">
					{#if hookUrl}
						<button
							type="button"
							class="min-w-0 truncate text-start font-mono text-[0.6875rem] text-base-700 transition-colors hover:text-base-900 dark:text-base-300 dark:hover:text-base-0"
							title={$i18n.t('Copy')}
							on:click={async () => {
								if (await copyToClipboard(hookUrl)) toast.success($i18n.t('Copied'));
							}}>{hookUrl}</button
						>
						<button
							type="button"
							class="shrink-0 text-xs text-base-400 transition-colors hover:text-base-800 dark:text-base-500 dark:hover:text-base-200"
							on:click={onRegenerate}>{$i18n.t('Regenerate')}</button
						>
					{:else}
						<span class="text-xs text-base-400 dark:text-base-500"
							>{$i18n.t('The URL appears once saved.')}</span
						>
					{/if}
				</div>
				<div class="flex min-h-7 items-center gap-x-1">
					<span class="me-1 text-xs text-base-400 dark:text-base-500">{$i18n.t('Allow GET')}</span>
					<Switch bind:state={webhookAllowGet} ariaLabel={$i18n.t('Allow GET')} />
				</div>
			{:else}
				<ScheduleTriggerFields
					bind:this={card.fields}
					bind:frequency={card.frequency}
					{fallbackStart}
					{onChange}
				/>
			{/if}
		</div>

		<div class="flex h-7 shrink-0 items-center">
			<Tooltip content={$i18n.t('Remove trigger')}>
				<button
					type="button"
					class="flex size-5 items-center justify-center rounded text-base-400 opacity-0 transition hover:text-base-800 focus-visible:opacity-100 group-hover:opacity-100 dark:text-base-500 dark:hover:text-base-200"
					aria-label={$i18n.t('Remove trigger')}
					on:click={() => removeTrigger(card)}
				>
					<XMark className="size-3" />
				</button>
			</Tooltip>
		</div>
	</div>
{:else}
	{#if !canManage}
		<div class={rowClass}>
			<span class="text-xs text-base-400 dark:text-base-500">{$i18n.t('No triggers')}</span>
		</div>
	{/if}
{/each}

{#if canManage}
	<button
		bind:this={addTriggerButton}
		type="button"
		class="{rowClass} w-full text-xs text-base-400 hover:text-base-800 dark:text-base-500 dark:hover:text-base-200"
		on:click={async () => {
			scheduleRows = [...scheduleRows, {}];
			await tick();
			onChange();
		}}
	>
		<Plus className="size-3" strokeWidth="2" />
		{$i18n.t('Add trigger')}
	</button>
{/if}
