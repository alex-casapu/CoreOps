/** @type {import('tailwindcss').Config} */
export default {
	content: ['./src/**/*.{html,js,svelte,ts}'],
	theme: {
		extend: {
			colors: {
				'co-bg':      '#0a0a0a',
				'co-surface': '#1a1a1a',
				'co-border':  '#2e2e2e',
				'co-accent':  '#7200CF',
				'co-green':   '#4ade80',
				'co-yellow':  '#facc15',
				'co-red':     '#f87171',
				'co-muted':   '#555555',
				'co-subtle':  '#999999'
			},
			fontFamily: {
				sans:  ['"IBM Plex Sans"', 'system-ui', 'sans-serif'],
				mono:  ['"IBM Plex Mono"', 'monospace']
			},
			borderRadius: {
				DEFAULT: '2px',
				sm: '2px',
				md: '2px',
				lg: '2px',
				xl: '2px',
				full: '9999px'
			}
		}
	},
	plugins: []
};
