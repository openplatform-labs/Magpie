import { provideZoneChangeDetection } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { sessionCancellationInterceptor } from '../app/session-lifecycle';
import { AdminSurfacesComponent } from './admin.component';

bootstrapApplication(AdminSurfacesComponent, { providers: [provideHttpClient(withInterceptors([sessionCancellationInterceptor])), provideZoneChangeDetection()] }).catch(console.error);
