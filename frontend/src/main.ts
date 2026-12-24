import { provideZoneChangeDetection, Type } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { AppComponent } from './app/app.component';
import { sessionCancellationInterceptor } from './app/session-lifecycle';

const start = (page: Type<unknown>) => bootstrapApplication(page, { providers: [provideHttpClient(withInterceptors([sessionCancellationInterceptor])), provideZoneChangeDetection()] });

// The A2UI admin page is a separate application; every other path is the console.
if (/^\/a2ui\/?$/.test(location.pathname)) import('./a2ui/admin.component').then(page => start(page.AdminSurfacesComponent)).catch(console.error);
else start(AppComponent).catch(console.error);
