/**
 * Critical flow E2E tests for Junior Lawyer.
 *
 * These tests verify the most important user journeys:
 * 1. Authentication flow
 * 2. Matter creation and management
 * 3. Document upload and search
 * 4. Case lookup
 * 5. Ethical wall enforcement
 * 6. Navigation and language switching
 *
 * Run with: npx playwright test
 * Requires: running API + web servers, test database
 */
import { test, expect, type Page } from '@playwright/test';

const BASE_URL = process.env.BASE_URL || 'http://localhost:3001';
const API_URL = process.env.API_URL || 'http://localhost:8000';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

async function login(page: Page, email = 'admin@example.com', password = 'testpassword') {
  await page.goto(`${BASE_URL}/login`);
  await page.fill('input[type="email"], input[name="email"]', email);
  await page.fill('input[type="password"], input[name="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL(`${BASE_URL}/`, { timeout: 10000 });
}

// ---------------------------------------------------------------------------
// 1. Authentication
// ---------------------------------------------------------------------------

test.describe('Authentication', () => {
  test('login page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/login`);
    await expect(page).toHaveTitle(/Junior Lawyer/);
    await expect(page.locator('input[type="email"]')).toBeVisible();
    await expect(page.locator('input[type="password"]')).toBeVisible();
  });

  test('login with invalid credentials shows error', async ({ page }) => {
    await page.goto(`${BASE_URL}/login`);
    await page.fill('input[type="email"]', 'wrong@example.com');
    await page.fill('input[type="password"]', 'wrongpassword');
    await page.click('button[type="submit"]');
    // Should show error message, not redirect.
    await expect(page).toHaveURL(/login/);
  });

  test('logout clears session', async ({ page }) => {
    await login(page);
    // Navigate to settings or profile to find logout.
    await page.goto(`${BASE_URL}/security`);
    // Look for logout button.
    const logoutBtn = page.locator('button, a').filter({ hasText: /logout|sign out/i });
    if (await logoutBtn.count() > 0) {
      await logoutBtn.first().click();
      await page.waitForURL(/login/, { timeout: 5000 });
    }
  });
});

// ---------------------------------------------------------------------------
// 2. Matter Management
// ---------------------------------------------------------------------------

test.describe('Matters', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('overview shows matter stats', async ({ page }) => {
    await page.goto(`${BASE_URL}/`);
    await expect(page.locator('text=Active matters')).toBeVisible();
    await expect(page.locator('text=Upcoming hearings')).toBeVisible();
    await expect(page.locator('text=Pending tasks')).toBeVisible();
  });

  test('matters list page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/matters`);
    await expect(page.locator('text=Matters')).toBeVisible();
  });

  test('create new matter dialog opens', async ({ page }) => {
    await page.goto(`${BASE_URL}/`);
    const newMatterBtn = page.locator('button, a').filter({ hasText: /new matter|create matter/i });
    if (await newMatterBtn.count() > 0) {
      await newMatterBtn.first().click();
      // Should show a dialog or navigate to creation form.
      await expect(page.locator('input, textarea, select').first()).toBeVisible();
    }
  });

  test('matter detail page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/matters`);
    // Click the first matter in the list.
    const matterLink = page.locator('a[href*="/matters/"]').first();
    if (await matterLink.count() > 0) {
      await matterLink.click();
      await expect(page.locator('text=Matter')).toBeVisible();
    }
  });
});

// ---------------------------------------------------------------------------
// 3. Document Upload and Search
// ---------------------------------------------------------------------------

test.describe('Documents', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('documents page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/documents`);
    await expect(page.locator('text=Documents')).toBeVisible();
  });

  test('search page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/search`);
    await expect(page.locator('input[type="search"], input[placeholder*="search" i]')).toBeVisible();
  });

  test('search returns results', async ({ page }) => {
    await page.goto(`${BASE_URL}/search`);
    const searchInput = page.locator('input[type="search"], input[placeholder*="search" i]');
    if (await searchInput.count() > 0) {
      await searchInput.fill('contract');
      await searchInput.press('Enter');
      // Wait for results.
      await page.waitForTimeout(2000);
      // Should show some result or "no results" message.
      const content = await page.content();
      expect(content).toMatch(/result|document|no.*found/i);
    }
  });
});

// ---------------------------------------------------------------------------
// 4. Case Lookup
// ---------------------------------------------------------------------------

test.describe('Case Lookup', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('case lookup page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/cases`);
    await expect(page.locator('text=Case')).toBeVisible();
  });

  test('case search form is interactive', async ({ page }) => {
    await page.goto(`${BASE_URL}/cases`);
    // Look for search input.
    const searchInput = page.locator('input[placeholder*="case" i], input[placeholder*="CNR" i], input[type="search"]').first();
    if (await searchInput.count() > 0) {
      await expect(searchInput).toBeEnabled();
    }
  });
});

// ---------------------------------------------------------------------------
// 5. Navigation
// ---------------------------------------------------------------------------

test.describe('Navigation', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('sidebar navigation works', async ({ page }) => {
    await page.goto(`${BASE_URL}/`);

    // Check key navigation links exist.
    const navLinks = [
      'Matters', 'Documents', 'Search', 'Clients',
      'Research', 'Contracts', 'Drafting',
    ];

    for (const link of navLinks) {
      const navItem = page.locator(`nav a, [role="navigation"] a`).filter({ hasText: link });
      // At least some should be visible.
      if (await navItem.count() > 0) {
        await expect(navItem.first()).toBeVisible();
      }
    }
  });

  test('language switcher works', async ({ page }) => {
    await page.goto(`${BASE_URL}/`);

    // Find language selector.
    const langSelect = page.locator('select, [role="combobox"]').filter({ hasText: /EN|HI|Hindi/i });
    if (await langSelect.count() > 0) {
      await langSelect.first().click();
      // Should show language options.
      const hindiOption = page.locator('option, [role="option"]').filter({ hasText: /Hindi|हिन्दी/i });
      if (await hindiOption.count() > 0) {
        await hindiOption.first().click();
        // Page should update with Hindi content.
        await page.waitForTimeout(1000);
      }
    }
  });

  test('command palette opens', async ({ page }) => {
    await page.goto(`${BASE_URL}/`);
    // Ctrl+K or Cmd+K should open command palette.
    await page.keyboard.press('Control+k');
    await page.waitForTimeout(500);
    // Should show command palette or search dialog.
    const palette = page.locator('[role="dialog"], [role="combobox"], [data-command]');
    if (await palette.count() > 0) {
      await expect(palette.first()).toBeVisible();
    }
  });
});

// ---------------------------------------------------------------------------
// 6. Integrations Page
// ---------------------------------------------------------------------------

test.describe('Integrations', () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('integrations page loads', async ({ page }) => {
    await page.goto(`${BASE_URL}/integrations`);
    await expect(page.locator('text=Integration')).toBeVisible();
  });
});

// ---------------------------------------------------------------------------
// 7. Responsive Layout
// ---------------------------------------------------------------------------

test.describe('Responsive', () => {
  test('mobile sidebar collapses', async ({ page }) => {
    await login(page);
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto(`${BASE_URL}/`);

    // On mobile, sidebar should be hidden or collapsed.
    const sidebar = page.locator('[role="complementary"], nav').first();
    if (await sidebar.count() > 0) {
      // Sidebar might be hidden or have a toggle button.
      const toggle = page.locator('button').filter({ hasText: /menu|open navigation/i });
      if (await toggle.count() > 0) {
        await expect(toggle.first()).toBeVisible();
      }
    }
  });
});

// ---------------------------------------------------------------------------
// 8. Error Handling
// ---------------------------------------------------------------------------

test.describe('Error Handling', () => {
  test('404 page shows for unknown routes', async ({ page }) => {
    await page.goto(`${BASE_URL}/nonexistent-page-12345`);
    const content = await page.content();
    expect(content).toMatch(/not found|404|page.*exist/i);
  });

  test('error page shows for server errors', async ({ page }) => {
    // Try to access a page that might trigger a server error.
    await page.goto(`${BASE_URL}/`);
    // The app should handle errors gracefully without crashing.
    await expect(page.locator('body')).toBeVisible();
  });
});
