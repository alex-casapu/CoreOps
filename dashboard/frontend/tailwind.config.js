/** @type {import('tailwindcss').Config} */
export default {
	content: ['./src/**/*.{html,js,svelte,ts}'],
	theme: {
		extend: {
			colors: {
				'co-bg':      '#0F0F0F',
				'co-surface': '#1A1A1A',
				'co-border':  '#2A2A2A',
				'co-accent':  '#7200CF',
				'co-green':   '#00FFBB',
				'co-muted':   '#6B7280'
			},
			fontFamily: {
				sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif']
			}
		}
	},
	plugins: []
};
