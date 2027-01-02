import { z } from "zod";

import { ROLES } from "../roles.ts";

export const Me = z.object({ id: z.number().int(), role: z.enum(ROLES), screens: z.array(z.string()) }).meta({ id: "Me" });
export const Login = z.object({ email: z.string().max(320), password: z.string().max(1000) });
