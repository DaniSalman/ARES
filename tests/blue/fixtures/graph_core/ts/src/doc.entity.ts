import { Column, Entity, PrimaryGeneratedColumn } from 'typeorm';

@Entity()
export class Doc {
  @PrimaryGeneratedColumn()
  id: string;

  @Column()
  ownerId: string;
}
