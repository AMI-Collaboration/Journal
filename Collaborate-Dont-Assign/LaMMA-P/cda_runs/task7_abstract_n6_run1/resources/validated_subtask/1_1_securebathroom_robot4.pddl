(define (problem securebathroom_robot4)
  (:domain robot4)
  (:objects
    robot4 - robot
    countertop - object
    cabinet - object
    bathroomlocation - object
  )
  (:init
    (at robot4 bathroomlocation)
  )
  (:goal
    (and
      (at-location cabinet bathroomlocation)
      (at-location countertop bathroomlocation)
      (object-close cabinet)
    )
  )
)