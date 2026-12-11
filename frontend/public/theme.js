// Applies the saved colour theme before the page paints. No saved choice means "follow the system".
try { var theme = localStorage.getItem('taskline.theme'); if (theme === 'dark' || theme === 'light') document.documentElement.dataset.theme = theme } catch (e) {}
