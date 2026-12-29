<script lang="ts" context="module">
	export const PROPERTY_TYPES = ['text', 'list', 'number', 'checkbox', 'date', 'datetime'] as const;
	export type NoteProperty = { type: (typeof PROPERTY_TYPES)[number]; value: any };
</script>

<script lang="ts">
	import { getContext, tick } from 'svelte';

	import dayjs from '$lib/dayjs';
	import DatePicker from '$lib/components/common/DatePicker.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Calendar from '$lib/components/icons/Calendar.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import CheckBox from '$lib/components/icons/CheckBox.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Hashtag from '$lib/components/icons/Hashtag.svelte';
	import ListBullet from '$lib/components/icons/ListBullet.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Text from '$lib/components/icons/Text.svelte';

	const i18n: any = getContext('i18n');

	export let properties: Record<string, NoteProperty> = {};
	export let editable = false;
	/** Types other notes give each property name, to suggest one; Obsidian keeps one per name. */
	export let knownTypes: Record<string, string> = {};
	/** Changed properties by name; null removes one. */
	export let onChange: (changes: Record<string, NoteProperty | null>) => void;

	let adding = false;
	// Folded or open, remembered on this device like the Pages panel.
	let collapsed = localStorage.getItem('note-properties-collapsed') === 'true';
	$: localStorage.setItem('note-properties-collapsed', String(collapsed));
	let newName = '';
	let nameInput: HTMLInputElement;

	export async function add() {
		collapsed = false;
		adding = true;
		await tick();
		nameInput?.focus();
	}

	// Each type shows as an icon, as in Obsidian and the task chips.
	const icons = {
		text: Text,
		list: ListBullet,
		number: Hashtag,
		checkbox: CheckBox,
		date: Calendar,
		datetime: Calendar
	};
	// $i18n.t('Text') $i18n.t('List') $i18n.t('Number') $i18n.t('Checkbox') $i18n.t('Date') $i18n.t('Date & time')
	const labels: Record<string, string> = {
		text: 'Text',
		list: 'List',
		number: 'Number',
		checkbox: 'Checkbox',
		date: 'Date',
		datetime: 'Date & time'
	};

	// Reserved names, as in Obsidian.
	const defaultType = (name: string) =>
		name === 'aliases' || name === 'tags' ? 'list' : (knownTypes[name] ?? 'text');

	const emptyValue = (type: string) =>
		type === 'list' ? [] : type === 'checkbox' ? false : type === 'number' ? null : '';

	function commitNew() {
		const name = newName.trim();
		adding = false;
		newName = '';
		if (!name || properties[name]) return;
		const type = defaultType(name) as NoteProperty['type'];
		onChange({ [name]: { type, value: emptyValue(type) } });
	}

	function convert(value: any, type: string) {
		if (type === 'list') return Array.isArray(value) ? value : value ? [String(value)] : [];
		if (type === 'checkbox') return value === true || value === 'true';
		if (type === 'number')
			return value === '' || value === null || isNaN(Number(value)) ? null : Number(value);
		return Array.isArray(value) ? value.join(', ') : (value ?? '');
	}

	const set = (name: string, type: string, value: any) =>
		onChange({ [name]: { type: type as NoteProperty['type'], value } });

	const empty = (property: NoteProperty) =>
		property.value === null ||
		property.value === '' ||
		(Array.isArray(property.value) && !property.value.length);

	const display = (property: NoteProperty) =>
		property.type === 'list'
			? convert(property.value, 'list').join(', ')
			: property.type === 'date'
				? dayjs(property.value).locale($i18n.language).format('ll')
				: property.type === 'datetime'
					? dayjs(property.value).locale($i18n.language).format('lll')
					: String(property.value);

	// One h-6 row per property: icon and name in a fixed column, then the value. Hover changes text only.
	const row =
		'group flex h-6 w-full min-w-0 items-center gap-2 text-start text-xs transition-colors';
	const nameColumn = 'flex w-28 shrink-0 items-center gap-1.5 text-base-500 dark:text-base-400';
	const valueColumn =
		'min-w-0 flex-1 truncate text-base-800 group-hover:text-base-1000 dark:text-base-100 dark:group-hover:text-base-0';
</script>

{#snippet value(property: NoteProperty)}
	{#if property.type === 'checkbox'}
		<div class="flex h-full items-center">
			<Checkbox state={property.value ? 'checked' : 'unchecked'} disabled disabledClassName="" />
		</div>
	{:else if empty(property)}
		<span class="{valueColumn} text-base-400! dark:text-base-500!">{$i18n.t('Empty')}</span>
	{:else}
		<span class={valueColumn}>{display(property)}</span>
	{/if}
{/snippet}

{#if Object.keys(properties).length || adding}
	<!-- The toggle sits a little left of the page's blocks; its rows are indented under it. -->
	<div class="mt-1 -mb-1 flex flex-col" role="group" aria-label={$i18n.t('Properties')}>
		<button
			type="button"
			class="flex h-6 w-fit items-center gap-1 ps-0.5 text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-0"
			aria-expanded={!collapsed}
			on:click={() => (collapsed = !collapsed)}
		>
			{$i18n.t('Properties')}
			{#if collapsed}<span class="tabular-nums text-base-400 dark:text-base-500"
					>{Object.keys(properties).length}</span
				>{/if}
			<ChevronRight
				className="size-2.5 shrink-0 transition-transform {collapsed
					? 'rtl:rotate-180'
					: 'rotate-90'}"
				strokeWidth="1.75"
			/>
		</button>
		{#if !collapsed}
			<div class="flex flex-col ps-3">
				{#each Object.entries(properties) as [name, property] (name)}
					{#if !editable}
						<div class={row}>
							<span class={nameColumn} title={$i18n.t(labels[property.type])}>
								<svelte:component this={icons[property.type]} className="size-3.5 shrink-0" />
								<span class="truncate">{name}</span>
							</span>
							{@render value(property)}
						</div>
					{:else}
						<div class={row}>
							<!-- The name holds the property's own actions: its type and removing it. -->
							<Dropdown align="start">
								<button
									type="button"
									class="{nameColumn} transition-colors hover:text-base-900 dark:hover:text-base-0"
									title={$i18n.t(labels[property.type])}
									aria-label={$i18n.t('Type of {{name}}', { name })}
								>
									<svelte:component this={icons[property.type]} className="size-3.5 shrink-0" />
									<span class="truncate">{name}</span>
								</button>
								<DropdownMenu slot="content" className="w-48">
									<DropdownSub contentClass="select-none z-50" sideOffset={6}>
										<button
											slot="trigger"
											type="button"
											class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem]"
										>
											<svelte:component this={icons[property.type]} className="size-3.5" />
											<span class="flex-1 text-start">{$i18n.t('Type')}</span>
											<span class="text-base-500">{$i18n.t(labels[property.type])}</span>
											<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
										</button>
										{#each PROPERTY_TYPES as type}
											<button
												type="button"
												role="menuitemradio"
												aria-checked={property.type === type}
												on:click={() => set(name, type, convert(property.value, type))}
											>
												<svelte:component this={icons[type]} className="size-3.5" />
												<span class="flex-1 text-start">{$i18n.t(labels[type])}</span>
												{#if property.type === type}<Check className="size-3! shrink-0" />{/if}
											</button>
										{/each}
									</DropdownSub>
									<hr class="border-base-50/30 dark:border-base-800/30" />
									<button type="button" on:click={() => onChange({ [name]: null })}>
										<GarbageBin className="size-3.5" />
										<span class="flex-1 text-start">{$i18n.t('Remove')}</span>
									</button>
								</DropdownMenu>
							</Dropdown>

							<!-- The value edits in place. -->
							{#if property.type === 'checkbox'}
								<div class="flex h-full items-center">
									<Checkbox
										state={property.value ? 'checked' : 'unchecked'}
										ariaLabel={name}
										on:change={(event) => set(name, 'checkbox', event.detail === 'checked')}
									/>
								</div>
							{:else if property.type === 'date'}
								<Dropdown role="dialog" ariaLabel={name} align="start">
									<button
										type="button"
										class="flex h-full min-w-0 flex-1 items-center text-start"
										aria-label={name}
									>
										{@render value(property)}
									</button>
									<DropdownMenu slot="content" className="w-60">
										<DatePicker
											value={property.value || null}
											onSelect={(value) => set(name, 'date', value)}
										/>
										{#if !empty(property)}
											<hr class="border-base-50/30 dark:border-base-800/30" />
											<button type="button" on:click={() => set(name, 'date', '')}
												>{$i18n.t('Clear')}</button
											>
										{/if}
									</DropdownMenu>
								</Dropdown>
							{:else}
								<input
									class="{valueColumn} h-full bg-transparent outline-hidden placeholder:text-base-400 dark:placeholder:text-base-500"
									type={property.type === 'number'
										? 'number'
										: property.type === 'datetime'
											? 'datetime-local'
											: 'text'}
									value={property.type === 'list'
										? convert(property.value, 'list').join(', ')
										: (property.value ?? '')}
									placeholder={$i18n.t('Empty')}
									aria-label={name}
									on:change={(event) => {
										const value = event.currentTarget.value;
										set(
											name,
											property.type,
											property.type === 'list'
												? value
														.split(',')
														.map((item) => item.trim())
														.filter(Boolean)
												: convert(value, property.type)
										);
									}}
									on:keydown={(event) => {
										if (event.key === 'Enter' || event.key === 'Escape') event.currentTarget.blur();
									}}
								/>
							{/if}
						</div>
					{/if}
				{/each}

				{#if adding}
					<input
						bind:this={nameInput}
						bind:value={newName}
						class="h-6 w-48 bg-transparent text-xs outline-hidden placeholder:text-base-400 dark:placeholder:text-base-500"
						list="note-property-names"
						placeholder={$i18n.t('Property name')}
						aria-label={$i18n.t('Property name')}
						on:blur={commitNew}
						on:keydown={(event) => {
							if (event.key === 'Enter') commitNew();
							if (event.key === 'Escape') {
								newName = '';
								adding = false;
							}
						}}
					/>
					<datalist id="note-property-names">
						{#each Object.keys(knownTypes).filter((name) => !properties[name]) as name}
							<option value={name} />
						{/each}
					</datalist>
				{:else if editable}
					<button
						type="button"
						class="flex h-6 w-fit items-center gap-1.5 text-xs text-base-400 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0"
						on:click={add}
					>
						<Plus className="size-3.5 shrink-0" strokeWidth="2" />
						<span>{$i18n.t('Add property')}</span>
					</button>
				{/if}
			</div>
		{/if}
	</div>
{/if}
