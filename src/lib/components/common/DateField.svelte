<script lang="ts">
	import { getContext } from 'svelte';
	import dayjs from 'dayjs';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DatePicker from '$lib/components/common/DatePicker.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** A date field that opens the month picker in place of the browser's date input. */
	export let value: string | null = null;
	export let min: string | null = null;
	export let ariaLabel = '';
	export let placeholder = '';
	export let className = '';
	export let onChange: (value: string) => void = () => {};

	let show = false;

	const pick = (next: string) => {
		show = false;
		if (next === value) return;
		value = next;
		onChange(next);
	};
</script>

<Dropdown role="dialog" {ariaLabel} bind:show align="start">
	<button
		type="button"
		class="{className} cursor-pointer text-start tabular-nums"
		aria-label={value
			? `${ariaLabel}: ${dayjs(value).locale($i18n.language).format('LL')}`
			: ariaLabel}
	>
		{value ? dayjs(value).locale($i18n.language).format('ll') : placeholder}
	</button>
	<!-- Just wide enough for the month: seven 1.75rem days, the picker's and menu's padding, the border. -->
	<DropdownMenu slot="content" className="w-[calc(7*1.75rem_+_1rem_+_2px)]">
		<DatePicker {value} {min} autofocus onSelect={pick} />
	</DropdownMenu>
</Dropdown>
