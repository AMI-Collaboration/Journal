(define (problem home_setup_problem)
  (:domain robot2)
  
  (:objects
    robot1 - robot
    robot2 - robot
    Egg Lettuce Cup Knife Plate Fridge SinkBasin LivingRoomItem1 LivingRoomItem2 LivingRoomItem3 LivingRoomItem4 LivingRoomItem5 LivingRoomItem6 LivingRoomItem7 ExerciseEquipment1 ExerciseEquipment2 ExerciseEquipment3 Towel Toiletries Bathroom 
    counterTop livingRoom kitchen bathroom storageArea exerciseArea 
    )

   (:init
     ; Robot locations and initial inaction state
     (at robot1 SinkBasin)
     (inaction robot1)

     ; Kitchen objects locations
     (at-location Egg Fridge)
     (at-location Lettuce Fridge)
     (at-location Cup SinkBasin)
     (at-location Knife SinkBasin)
     (at-location Plate SinkBasin)

     ; Robot locations and initial inaction state for Robot2
     (inaction robot2)

   )
   
   (:goal
      (and
        ; Goals for Robot1 in the kitchen domain should be specified here.
        
        ; Goals for Robot2 regarding clearing space and setting up exercise area.
      )
   )
)