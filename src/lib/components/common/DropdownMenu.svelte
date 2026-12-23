<script lang="ts">
	export let className = '';
	export let style = '';
</script>

<div
	class={`app-dropdown-menu rounded-xl! p-0.5! border border-base-100 dark:border-base-800 z-50 bg-base-0 dark:bg-base-850 dark:text-base-0 shadow-lg ${className} high-contrast:max-md:[&>button,&>.dropdown-items>button]:min-h-9 high-contrast:max-md:[&>a]:min-h-9 [&>button,&>.dropdown-items>button]:flex [&>button,&>.dropdown-items>button]:w-full [&>button,&>.dropdown-items>button]:h-[1.6875rem] [&>button,&>.dropdown-items>button]:items-center [&>button,&>.dropdown-items>button]:gap-2 [&>button,&>.dropdown-items>button]:rounded-xl! [&>button,&>.dropdown-items>button]:px-2! [&>button,&>.dropdown-items>button]:text-[0.8125rem] [&>button:hover,&>.dropdown-items>button:hover]:bg-base-50/60 dark:[&>button:hover,&>.dropdown-items>button:hover]:bg-base-800/60 [&>a]:flex [&>a]:w-full [&>a]:h-[1.6875rem] [&>a]:items-center [&>a]:gap-2 [&>a]:rounded-xl! [&>a]:px-2! [&>a]:text-[0.8125rem] [&>a:hover]:bg-base-50/60 dark:[&>a:hover]:bg-base-800/60 [&>button_svg,&>.dropdown-items>button_svg]:size-3.5 [&>a_svg]:size-3.5 [&>hr,&>.dropdown-items>hr]:my-0.5 [&>hr,&>.dropdown-items>hr]:mx-1`}
	{style}
>
	<slot />
</div>
