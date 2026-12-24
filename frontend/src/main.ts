import { provideZoneChangeDetection } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { AppComponent } from './app/app.component';
import { sessionCancellationInterceptor } from './app/session-lifecycle';

// The A2UI admin page is a separate application; every other path is the console.
if (/^\/a2ui\/?$/.test(location.pathname)) import('./a2ui/main').catch(console.error);
else bootstrapApplication(AppComponent, { providers: [provideHttpClient(withInterceptors([sessionCancellationInterceptor])), provideZoneChangeDetection()] }).catch(console.error);
